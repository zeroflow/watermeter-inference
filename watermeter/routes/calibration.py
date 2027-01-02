"""Arrow calibration routes (arrows_mode: calibrated)."""

import asyncio
import base64
import json
import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from .. import config_utils, watermeter_service
from ..archive_labels import frames_since_move, get_archive_labels
from ..arrow_calibration import (
    CalibrationError,
    _same_roi,
    calibrate_from_archive,
    decode_image,
    encode_jpeg,
    fits_worse,
    load_picture,
    load_pivot_overrides,
    load_previous,
    render_overlay,
    save_calibration,
)
from ..calibrated_arrows import (
    analog_rois_from_config,
    calibration_path,
    compare_readings,
    cuts_off_needle,
    dial_doubts,
    matching_dial,
    outdated_because,
)
from ..calibration_session import ROI_ID_RE, SessionBusy, SessionError
from ..camera_position import QUESTION_OPEN, get_camera_position
from ..inference import get_inference_service
from ..job_guard import JobRefused
from ..opencv_arrows import colour_settings
from ..recognition import RecognitionHangs
from .camera_position import camera_summary

logger = logging.getLogger(__name__)

router = APIRouter()

_calibration_lock = asyncio.Lock()


class CalibrateRequest(BaseModel):
    """Optional parameters for a calibration run."""

    max_frames: int = Field(300, ge=20, le=2000, description="Archive frames to use, spread over the archive")


@router.post(
    "/api/arrows/calibrate",
    tags=["Models"],
    summary="Calibrate arrow dials",
    description=(
        "Compute the per-dial geometry for arrows_mode 'calibrated' (scale ticks, needle pivot incl. "
        "parallax, offsets) from the raw-image archive (alignment.archive_raw_images). Writes the "
        "calibration file and hot-reloads when arrows_mode is 'calibrated'. Takes about a minute. "
        "The present calibration stays (422) if the new one fits clearly worse on the same images."
    ),
)
async def calibrate_arrows(request: Optional[CalibrateRequest] = None):
    """Run the calibration in a worker thread and return its report."""
    if _calibration_lock.locked():
        return JSONResponse({"success": False, "message": "Calibration already running"}, status_code=409)
    try:
        get_archive_labels().refuse_others()
    except JobRefused as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=e.status_code)
    camera = get_camera_position()
    if camera.question:
        return JSONResponse({"success": False, "message": QUESTION_OPEN}, status_code=409)
    async with _calibration_lock:
        service = watermeter_service.get_service()
        config, picture = service.config, camera.picture(service.config)
        try:
            path = calibration_path(config)
        except ValueError as e:
            return JSONResponse({"success": False, "message": str(e)}, status_code=400)
        archive_dir = Path(config.get("alignment", {}).get("archive_dir", "/data/raw_archive"))
        max_frames = (request or CalibrateRequest()).max_frames
        try:
            made_for = load_picture(path)
            fits = made_for is not None and not camera.mismatch(made_for, picture)
            overrides = load_pivot_overrides(path) if fits else {}  # manual pivots of this picture survive
            previous = load_previous(path) if fits else None
            only = {}
            if camera.since:
                only["files"] = (await asyncio.to_thread(frames_since_move, config))[0]
            dials, report = await asyncio.to_thread(
                calibrate_from_archive,
                config,
                archive_dir,
                max_frames,
                pivot_overrides=overrides,
                previous=previous,
                **only,
            )
            if camera.picture(service.config) != picture:
                raise CalibrationError("the reference image, rotation, lens or tilt changed meanwhile")
            worse = fits_worse(report)
            if worse:
                raise CalibrationError(worse)
        except CalibrationError as e:
            logger.warning(f"Arrow calibration failed: {e}")
            return JSONResponse({"success": False, "message": str(e)}, status_code=422)
        except Exception as e:
            logger.error(f"Arrow calibration error: {e}")
            return JSONResponse({"success": False, "message": f"Error: {e}"}, status_code=500)

        save_calibration(path, dials, report, pivot_overrides=overrides, picture=picture)
        reloaded = config.get("inference", {}).get("arrows_mode") == "calibrated"
        if reloaded:
            try:
                get_inference_service().reload_models(config)
            except RecognitionHangs as e:
                return JSONResponse({"success": False, "message": str(e)}, status_code=500)
        logger.info(f"Arrow calibration written to {path} ({sorted(dials)}), reloaded={reloaded}")
        return JSONResponse({"success": True, "calibration_file": str(path), "reloaded": reloaded, "report": report})


@router.get(
    "/api/arrows/calibration",
    tags=["Models"],
    summary="Current arrow calibration",
    description="Return the stored arrow calibration (geometry per dial plus the report of the run).",
)
async def get_arrow_calibration():
    """Return the calibration file contents, or 404 if none was computed yet."""
    try:
        path = calibration_path(watermeter_service.get_service().config)
    except ValueError as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=400)
    if not path.exists():
        return JSONResponse({"success": False, "message": f"No calibration at {path}"}, status_code=404)
    try:
        return JSONResponse({"success": True, "calibration": json.loads(path.read_text())})
    except Exception as e:
        return JSONResponse({"success": False, "message": f"Unreadable calibration: {e}"}, status_code=500)


# --- calibration tab (collection session) --------------------------------------------------------


class CollectRequest(BaseModel):
    """Collection target: hours or aligned frames."""

    type: str = Field(..., description="'hours' or 'frames'")
    value: float = Field(..., description="target duration in hours or number of aligned frames")


class PivotRequest(BaseModel):
    """Manual needle pivot in crop pixel coordinates."""

    x: float
    y: float


def calibration_runs(service) -> bool:
    """Whether one of the two ways to calibrate is at work."""
    return _calibration_lock.locked() or service.calibration_session.progress == "running"


def _session_call(fn, *args, calibrates: bool = False):
    """Run a session method and map its errors to HTTP status codes."""
    try:
        if calibrates:
            get_archive_labels().refuse_others()
        fn(*args)
    except SessionError as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=400)
    except (SessionBusy, JobRefused) as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=409)
    return JSONResponse({"success": True, "session": watermeter_service.get_service().calibration_session.status()})


def _current_crop(service, roi_id: str):
    """Decoded ROI crop of the last reading, or None."""
    for pred in (service.current_state or {}).get("predictions", []) or []:
        if pred.get("id") == roi_id and pred.get("image_base64"):
            return decode_image(base64.b64decode(pred["image_base64"]))
    return None


def _current_class(service, roi_id: str):
    for pred in (service.current_state or {}).get("predictions", []) or []:
        if pred.get("id") == roi_id:
            return pred.get("class")
    return None


def _load_calibration_doc(config: dict):
    try:
        return json.loads(calibration_path(config).read_text())
    except (OSError, ValueError):
        return None


def _fitting_dials(doc: dict | None, config: dict) -> dict:
    """The stored dials, or none if they were calibrated for another picture."""
    return {} if outdated_because(doc, config) else (doc or {}).get("dials") or {}


def _compare_readings(service, config: dict, doc: dict | None) -> tuple[dict, list[str]]:
    """Per dial of the last reading: value and angle without and with the calibration.

    Also the dials whose calibration has a fixed brightness limit that removes a good part of their needle.
    """
    rois = analog_rois_from_config(config) or {}
    stored = _fitting_dials(doc, config)
    inference = config.get("inference", {})
    result, cut_off = {}, []
    for rid, roi in rois.items():
        crop = _current_crop(service, rid)
        if crop is not None:
            dial = matching_dial(stored.get(rid), crop, roi)
            result[rid] = compare_readings(crop, dial, inference)
            if dial is not None and cuts_off_needle(crop, dial, inference):
                cut_off.append(rid)
    return result, cut_off


def _bad_roi_id(roi_id: str):
    if not ROI_ID_RE.match(roi_id):
        return JSONResponse({"success": False, "message": f"invalid ROI id {roi_id!r}"}, status_code=400)
    return None


@router.get(
    "/api/calibration/status",
    tags=["Calibration"],
    summary="Calibration tab status",
    description="Collection session, calibration job and a per-dial summary of the stored calibration.",
)
async def calibration_status():
    service = watermeter_service.get_service()
    try:
        config = config_utils.redact(service.config)
    except config_utils.SecretError as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=500)
    doc = _load_calibration_doc(config)
    summary = None
    outdated = outdated_because(doc, config) if doc else ""
    if doc:
        rois = analog_rois_from_config(config) or {}
        dials = {}
        for rid, d in (doc.get("dials") or {}).items():
            dials[rid] = {
                "pivot_source": d.get("pivot_source"),
                "pivot": d.get("pivot"),
                "ticks": d.get("n_ticks"),
                "offset": d.get("offset"),
                "crop_size": d.get("crop_size"),
                "stale": bool(outdated) or rid in rois and not _same_roi(d.get("roi", {}), rois[rid]),
                "value": _current_class(service, rid),
            }
        summary = {
            "created_at": doc.get("created_at"),
            "report": doc.get("report"),
            "dials": dials,
            "pivot_overrides": doc.get("pivot_overrides") or {},
            "outdated": outdated,
        }
    try:
        readings, cut_off = await asyncio.to_thread(_compare_readings, service, config, doc)
    except Exception as e:  # broken geometry in the file: the page still has to offer a new calibration
        logger.warning(f"Calibration cannot be compared: {e}")
        readings, cut_off = {}, []
    return JSONResponse(
        {
            "success": True,
            "arrows_mode": config.get("inference", {}).get("arrows_mode", "model"),
            "analog_ids": sorted((analog_rois_from_config(config) or {}).keys()),
            "session": service.calibration_session.status(),
            "calibration": summary,
            "readings": readings,
            "needle_cut_off": cut_off,
            "camera": await asyncio.to_thread(camera_summary, service),
            "no_needle": list(dial_doubts(config, get_inference_service().get_classifier("arrows")).no_needle),
        }
    )


@router.post("/api/calibration/collect/start", tags=["Calibration"], summary="Start collecting calibration frames")
async def calibration_collect_start(request: CollectRequest):
    return _session_call(watermeter_service.get_service().calibration_session.start, request.type, request.value)


@router.post("/api/calibration/collect/stop", tags=["Calibration"], summary="Stop collecting (keep frames)")
async def calibration_collect_stop():
    return _session_call(watermeter_service.get_service().calibration_session.stop)


@router.post("/api/calibration/run", tags=["Calibration"], summary="Calibrate from the collected frames now")
async def calibration_run():
    return _session_call(watermeter_service.get_service().calibration_session.run, calibrates=True)


@router.get(
    "/api/calibration/preview/{roi_id}.jpg",
    tags=["Calibration"],
    summary="Dial preview with calibration overlay",
    description="Last reading's crop with ticks, ellipse, pivot and tip drawn (plain crop without calibration).",
)
async def calibration_preview(roi_id: str):
    bad = _bad_roi_id(roi_id)
    if bad:
        return bad
    service = watermeter_service.get_service()
    crop = _current_crop(service, roi_id)
    if crop is None:
        return JSONResponse({"success": False, "message": "no reading for this dial yet"}, status_code=404)
    config = service.config
    stored = _fitting_dials(_load_calibration_doc(config), config)
    dial = matching_dial(stored.get(roi_id), crop, (analog_rois_from_config(config) or {}).get(roi_id))
    inf = config.get("inference", {})
    out = render_overlay(
        crop,
        dial,
        **colour_settings(inf),
        tip_percentile=(inf.get("calibrated_arrows", {}) or {}).get("tip_percentile", 95.0),
    )
    return Response(content=encode_jpeg(out), media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post("/api/calibration/pivot/{roi_id}", tags=["Calibration"], summary="Set a manual needle pivot")
async def calibration_set_pivot(roi_id: str, request: PivotRequest):
    bad = _bad_roi_id(roi_id)
    if bad:
        return bad
    service = watermeter_service.get_service()
    crop = _current_crop(service, roi_id)
    if crop is None:
        return JSONResponse({"success": False, "message": "no reading for this dial yet"}, status_code=400)
    rois = analog_rois_from_config(service.config) or {}
    crop_roi = ((service.current_state or {}).get("analog_rois") or {}).get(roi_id)
    if roi_id not in rois or crop_roi is None or not _same_roi(crop_roi, rois[roi_id]):
        # the ROI wizard changed the config after the last reading: the preview shows the old crop
        return JSONResponse(
            {"success": False, "message": "the ROI changed since the last reading -- take a new reading first"},
            status_code=409,
        )
    h, w = crop.shape[:2]
    if not (0 <= request.x < w and 0 <= request.y < h):
        return JSONResponse({"success": False, "message": f"pivot outside the {w}x{h} crop"}, status_code=400)
    return _session_call(service.calibration_session.set_pivot_override, roi_id, request.x, request.y, calibrates=True)


@router.delete("/api/calibration/pivot/{roi_id}", tags=["Calibration"], summary="Back to the automatic pivot")
async def calibration_clear_pivot(roi_id: str):
    bad = _bad_roi_id(roi_id)
    if bad:
        return bad
    return _session_call(watermeter_service.get_service().calibration_session.clear_pivot_override, roi_id, calibrates=True)
