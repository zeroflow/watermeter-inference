"""ROI configuration routes: rotation, markers, digits, analogs."""

import asyncio
import base64
import logging
import os
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, model_validator

from .. import config_utils, watermeter_service
from ..calibrated_arrows import CalibratedArrowDetector, lacks_needle
from ..camera_position import get_camera_position
from ..config_changes import CONFIG_PATH, update_running_config
from ..health import format_age
from ..image_pipeline import BrokenImage, decode_image
from ..inference import get_inference_service
from ..job_guard import VIEW_SUGGESTION, JobRefused, get_job_guard
from ..json_files import cause
from ..opencv_arrows import OpenCVArrowDetector
from ..picture_geometry import Geometry, ImpossibleView, View, correct
from ..position_utils import REGIONS, region_checked, regions_to_check
from ..recognition import recognize_image
from ..region_result import carried, compare, summary
from ..region_search import find_regions
from ..training_manager import get_training_manager
from ..url_guard import FETCH_ERRORS, UrlRefused, describe_fetch_error, fetch, syntax_error
from ..view_change import (
    MOVED,
    TO_CHECK,
    MarkersChanged,
    NotApplied,
    Outdated,
    ReferenceReplaced,
    change_view,
    state_mark,
)
from ..view_suggestion import NeedleColour, NoSuggestion, Suggestion, suggest
from .calibration import calibration_runs

logger = logging.getLogger(__name__)

router = APIRouter()

REFERENCE_PATH = Path("/data/reference_raw.jpg")  # the frame the regions are drawn on
NOT_COMPLETE = "The camera did not send a complete image. An existing reference image was kept."


# --- Pydantic models ---


class RotationSubmission(BaseModel):
    rotation: float


class FisheyeSubmission(BaseModel):
    fisheye_correction: float
    include_rotation: bool = True


class ViewSubmission(BaseModel):
    """The whole correction, to be shown or saved. 0 is no correction."""

    rotation: float = Field(0, ge=-360, le=360)
    fisheye_correction: float = Field(0, ge=-1, le=1)
    tilt_x: float = Field(0, ge=-30, le=30)
    tilt_y: float = Field(0, ge=-30, le=30)


class SuggestionRequest(BaseModel):
    """The rotation shown at the moment: of two results that differ by half a turn, the nearer one is taken."""

    rotation: float = Field(0, ge=-360, le=360)


class RoiBounds(BaseModel):
    x: float
    y: float
    width: float
    height: float


class Region(BaseModel):
    """A box as shares of the corrected image, as the search offers it."""

    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(ge=0.01, le=1, allow_inf_nan=False)
    height: float = Field(ge=0.01, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def _inside(self) -> "Region":
        if self.x + self.width > 1.0005 or self.y + self.height > 1.0005:  # both are rounded
            raise ValueError("a region is not within the image")
        return self

    def rounded(self) -> dict:
        return {key: round(value, 4) for key, value in self.model_dump().items()}


class SetupSubmission(BaseModel):
    """What was found and confirmed. Null: not part of it, so the saved ones stay."""

    mark: str
    view: ViewSubmission | None = None
    markers: list[Region] | None = Field(None, min_length=2, max_length=2)
    digits: list[Region] | None = Field(None, min_length=1, max_length=6)
    analogs: list[Region] | None = Field(None, min_length=1, max_length=6)


class RegionsRequest(SuggestionRequest):
    """``view``: search with this correction, as after a turn by hand, in place of calculating one."""

    view: ViewSubmission | None = None


class PreviewRequest(RoiBounds):
    """``view``: the correction that the region belongs to, if it is not saved yet."""

    view: ViewSubmission | None = None


class MarkersSubmission(BaseModel):
    markers: list[RoiBounds]


class DigitsSubmission(BaseModel):
    count: int
    rois: list[RoiBounds]


class AnalogsSubmission(BaseModel):
    count: int
    rois: list[RoiBounds]


# --- Helper ---


def _store_reference(data: bytes) -> None:
    """Replace the reference image, only by a complete image and only as a whole.

    Raises:
        BrokenImage: the camera sent something else.
        OSError: the image could not be stored.
    """
    if decode_image(data) is None:
        raise BrokenImage(NOT_COMPLETE)
    REFERENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=REFERENCE_PATH.parent, prefix=REFERENCE_PATH.name, suffix=".tmp")  # created 0600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())  # after a power cut a damaged reference would stop the readings
        os.chmod(tmp, 0o644)
        os.replace(tmp, REFERENCE_PATH)
    except BaseException:
        os.unlink(tmp)
        raise
    logger.info(f"Reference image saved: {REFERENCE_PATH}")


def _compare_and_store(data: bytes) -> None:
    """Replace the reference image after it was noted whether the camera was moved. Raises like _store_reference."""
    service = watermeter_service.get_service()
    if decode_image(data) is None:
        raise BrokenImage(NOT_COMPLETE)
    get_camera_position().new_reference(data, service.views_in_use(), lambda: _store_reference(data))
    service.calibration_session.camera_changed()


async def _replace_reference(data: bytes, broken_status: int) -> JSONResponse | None:
    """Store a fetched image as the reference. Returns the answer for the browser if that failed."""
    try:
        await asyncio.to_thread(_compare_and_store, data)
        return None
    except BrokenImage as e:
        reason, status = str(e), broken_status
    except OSError as e:
        problem = e.strerror or type(e).__name__
        reason = f"The image could not be stored: {problem}. An existing reference image was kept."
        status = 500
    logger.error(reason)
    return JSONResponse({"success": False, "message": reason}, status_code=status)


def _reference_info() -> dict | None:
    """When the reference image was taken and how old it is by the clock of the server; None without an image."""
    try:
        taken = REFERENCE_PATH.stat().st_mtime
    except OSError:
        return None
    now = datetime.now().astimezone()
    seconds = max(0, int(now.timestamp() - taken))
    return {
        "taken_at": datetime.fromtimestamp(taken).astimezone().isoformat(timespec="seconds"),
        "age_seconds": seconds,
        "age": format_age(seconds),
    }


def _load_corrected_reference(view: ViewSubmission | None = None):
    """Load reference image with lens correction, tilt and rotation applied: the saved ones, or those of ``view``.

    Returns (img, height, width).
    Raises FileNotFoundError if the reference image does not exist or cannot be read.
    """
    reference_path = REFERENCE_PATH
    if not reference_path.exists():
        raise FileNotFoundError(f"Reference image not found: {reference_path}")

    img = cv2.imread(str(reference_path))
    if img is None:
        raise FileNotFoundError(f"Reference image could not be read: {reference_path}")

    img = correct(img, _view_of(view) if view else View.from_config(watermeter_service.get_service().config))
    height, width = img.shape[:2]
    return img, height, width


def _view_of(submission: ViewSubmission) -> View:
    return View(submission.fisheye_correction, submission.tilt_x, submission.tilt_y, submission.rotation)


def _view_values(submission: ViewSubmission) -> dict[str, float | None]:
    """As they are saved. All but the rotation are not written if they are 0."""
    values = {key: round(getattr(submission, key), 4) or None for key in ("fisheye_correction", "tilt_x", "tilt_y")}
    return {"rotation": round(submission.rotation, 4), **values}


async def _change(values: dict, regions: dict | None = None, mark: str | None = None) -> str | JSONResponse:
    """change_view(), or the answer for the browser if it failed."""
    try:
        return await change_view(values, regions, mark)
    except ImpossibleView as e:
        return JSONResponse({"success": False, "message": f"Not saved. {e}"}, status_code=422)
    except (Outdated, ReferenceReplaced, MarkersChanged, NotApplied) as e:
        status = 409 if isinstance(e, (Outdated, ReferenceReplaced)) else 500
        return JSONResponse({"success": False, "message": str(e)}, status_code=status)
    except Exception as e:
        reason = config_utils.describe_error(e)
        logger.error(f"Error saving correction or regions: {reason}")
        return JSONResponse({"success": False, "message": f"Not saved. Nothing was changed: {reason}"}, status_code=500)


def _preview(view: View) -> JSONResponse:
    """The reference image with a correction that is not saved. Blocks."""
    try:
        if not REFERENCE_PATH.exists():
            return JSONResponse({"success": False, "message": "No reference image"}, status_code=404)
        img = cv2.imread(str(REFERENCE_PATH))
        if img is None:
            return JSONResponse({"success": False, "message": "Cannot read reference image"}, status_code=500)
        _, buffer = cv2.imencode(".jpg", correct(img, view), [cv2.IMWRITE_JPEG_QUALITY, 85])
        encoded = base64.b64encode(buffer).decode("utf-8")
        return JSONResponse({"success": True, "image": f"data:image/jpeg;base64,{encoded}"})
    except ImpossibleView as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=422)
    except Exception as e:
        logger.error(f"Error generating correction preview: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


def _suggest(rotation: float, colour: NeedleColour) -> Suggestion:
    """Raises FileNotFoundError without a reference image. Blocks."""
    image = decode_image(REFERENCE_PATH.read_bytes())
    if image is None:
        raise NoSuggestion("No suggestion. The reference image is damaged. Select Reload image.")
    return suggest(image, rotation, colour)


def _about(found: Suggestion) -> list[str]:
    """What the owner has to know about a suggested correction."""
    message = []
    if found.tilt_x or found.tilt_y:
        message.append(f"The camera looks at the meter from the side, by about {found.sideways:.0f}°.")
    if not found.direction_sure:
        message.append("The direction is unsure. Turn the image until the digits are upright.")
    return message


def _find_regions(request: RegionsRequest, colour: NeedleColour) -> dict:
    """The answer of find-regions. Raises like _suggest, and ImpossibleView. Blocks."""
    config = config_utils.load_config(CONFIG_PATH) if CONFIG_PATH.exists() else {}
    mark = state_mark(config)  # before the image is read: a change from now on is noticed at the save
    image = decode_image(REFERENCE_PATH.read_bytes())
    if image is None:
        raise NoSuggestion("Nothing was searched. The reference image is damaged. Select Reload image.")
    height, width = image.shape[:2]
    try:
        saved_view = View.from_config(config)
    except (TypeError, ValueError):  # edited by hand
        saved_view = View()

    refused, about, sure = "", [], None
    if request.view:
        view = _view_of(request.view)
    else:
        try:
            suggested = suggest(image, request.rotation, colour)
            view = View(suggested.lens, suggested.tilt_x, suggested.tilt_y, suggested.rotation)
            about, sure = _about(suggested), suggested.direction_sure
        except NoSuggestion as e:
            refused, view = str(e).removeprefix("No suggestion. "), saved_view

    geometry = Geometry(view, width, height)
    before = Geometry(saved_view, width, height) if view != saved_view else None
    saved = {name: carried(config, name, before, geometry) for name in REGIONS}
    size = np.array(geometry.size)
    names = [(np.array([r["x"] + r["width"] / 2, r["y"] + r["height"] / 2]) * size).tolist() for r in saved["analogs"]]
    found = find_regions(correct(image, view), geometry, colour, with_dials=not refused, earlier_dials=names)
    if not (found.digits or found.dials):
        raise NoSuggestion(f"No digits and no dials were found. {refused}".strip())

    message = [summary(found), *about]
    if refused:
        message += [f"The correction was not calculated. {refused}"]
        message += ["The digits were looked for in the image as it is corrected now."]
    correction = {
        "rotation": view.rotation,
        "fisheye_correction": view.lens,
        "tilt_x": view.tilt_x,
        "tilt_y": view.tilt_y,
    }
    return {
        "mark": mark,
        "view": None if refused else correction,
        "direction_sure": sure,  # null: not known, because the correction was given
        "message": " ".join(message),
        "regions": compare(config, found, saved),
    }


async def _search(what: str, search: Callable[..., Any], request: Any) -> Any:
    """Run a search in the reference image as the only one. Returns its result, or the answer with the refusal."""
    service = watermeter_service.get_service()
    if (service.config.get("images") or {}).get("process_separate", False):
        message = (
            "The app fetches one image per digit and dial. They are not corrected, so there is nothing to suggest."
        )
        return JSONResponse({"success": False, "message": message}, status_code=409)
    try:
        if calibration_runs(service):
            raise JobRefused("The dials are being calibrated. Try again when that is finished", 409)
        if get_training_manager().busy:
            raise JobRefused("A training or benchmark is running. Try again when it is finished", 409)
        with get_job_guard().run(VIEW_SUGGESTION, "A suggestion is being calculated. Wait for it"):
            return await asyncio.to_thread(search, request, NeedleColour.from_config(service.config))
    except JobRefused as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=e.status_code, headers=e.headers)
    except FileNotFoundError:
        return JSONResponse({"success": False, "message": "There is no reference image yet."}, status_code=404)
    except (NoSuggestion, ImpossibleView) as e:
        logger.info(f"No {what} from the reference image: {e}")
        return JSONResponse({"success": False, "message": str(e)}, status_code=422)
    except Exception as e:
        logger.error(f"Error calculating a {what}: {e}", exc_info=True)
        return JSONResponse({"success": False, "message": f"No {what}. Error: {cause(e)}"}, status_code=500)


def _apply_markers(config: dict) -> None:
    service = watermeter_service.get_service()
    service.reload_config(config)
    service.invalidate_marker_cache()


# --- Routes ---


@router.post(
    "/api/roi/fetch-image",
    tags=["ROI Setup"],
    summary="Fetch reference image",
    description="Fetch the reference image from configured remote URL and save locally for ROI configuration",
)
async def fetch_roi_reference_image():
    """Fetch the reference image from remote URL and save locally."""
    try:
        service = watermeter_service.get_service()
        image_src = service.config.get("images", {}).get("src", "")

        if not image_src:
            return JSONResponse({"success": False, "message": "No image source configured"}, status_code=400)

        # Fetch image from remote URL
        response = await fetch(image_src, 30.0)

        failed = await _replace_reference(response.content, 502)
        if failed:
            return failed

        return JSONResponse(
            {"success": True, "message": "Image fetched successfully", "reference_image": _reference_info()}
        )

    except UrlRefused as e:
        reason = f"The camera address is not allowed: {e}."
        logger.error(reason)
        return JSONResponse({"success": False, "message": reason}, status_code=400)
    except FETCH_ERRORS as e:
        reason = f"Could not fetch {config_utils.mask_url(image_src)}: {describe_fetch_error(e)}"
        logger.error(reason)
        return JSONResponse({"success": False, "message": reason}, status_code=502)
    except Exception as e:
        reason = config_utils.describe_error(e)
        logger.error(f"Error fetching reference image: {reason}")
        return JSONResponse({"success": False, "message": f"Error: {reason}"}, status_code=500)


@router.post(
    "/api/roi/image-source",
    tags=["ROI Setup"],
    summary="Set image source URL",
    description="Validate and save the camera image source URL, fetch a reference image",
)
async def set_image_source(request: Request):
    """Validate image source URL, fetch image, save to config."""
    try:
        data = await request.json()
        submitted = data.get("url", "").strip()

        if not submitted:
            return JSONResponse({"success": False, "message": "URL is required"}, status_code=400)

        # The page shows stored credentials as a placeholder: put them back, but only for the same camera
        def _set_source(config):
            config_utils.refuse_unclear_secrets(config)  # an alias would keep the old credentials elsewhere
            restored = config_utils.restore_url(submitted, (config.get("images") or {}).get("src"))
            config.setdefault("images", {})["src"] = restored
            config_utils.refuse_unclear_secrets(config)
            return restored

        def _load():
            return config_utils.load_config(CONFIG_PATH) if CONFIG_PATH.exists() else {}

        try:
            url = _set_source(await asyncio.to_thread(_load))
        except config_utils.SecretError as e:
            return JSONResponse({"success": False, "message": str(e)}, status_code=400)

        # Basic URL validation
        problem = syntax_error(url)
        if problem:
            return JSONResponse({"success": False, "message": problem}, status_code=400)

        # Try to fetch the image
        try:
            resp = await fetch(url, 10.0)
        except UrlRefused as e:
            reason = f"The camera address is not allowed: {e}."
            logger.warning(reason)
            return JSONResponse({"success": False, "message": reason}, status_code=400)
        except Exception as e:
            reason = f"Could not fetch {config_utils.mask_url(url)}: {describe_fetch_error(e)}"
            logger.warning(reason)
            return JSONResponse({"success": False, "message": reason})

        failed = await _replace_reference(resp.content, 200)  # like a failed fetch above
        if failed:
            return failed

        # Update config
        def _update(config):
            if _set_source(config) != url:  # the file can have changed during the fetch
                raise config_utils.SecretError("The saved camera address changed in the meantime. Try again.")

        try:
            await update_running_config(_update)
        except config_utils.SecretError as e:
            return JSONResponse({"success": False, "message": str(e)}, status_code=409)

        logger.info(f"Image source saved: {config_utils.mask_url(url)}")

        # The page replaces what was typed by this, so the credentials do not stay on screen
        return JSONResponse(
            {
                "success": True,
                "message": "Image source saved successfully",
                "url": config_utils.redact_url(url),
                "secret_stored": config_utils.SECRET_PLACEHOLDER in config_utils.redact_url(url),
                "reference_image": _reference_info(),
            }
        )

    except Exception as e:
        reason = config_utils.describe_error(e)
        logger.error(f"Error setting image source: {reason}")
        return JSONResponse({"success": False, "message": f"Error: {reason}"}, status_code=500)


@router.get("/api/roi/corrected-reference-image", tags=["ROI Setup"], summary="Get corrected reference image")
async def corrected_reference_image():
    """Return the reference image with all corrections applied (lens, tilt and rotation, on an expanded canvas).

    This is the authoritative corrected image that the frontend displays for ROI selection.
    Coordinates captured on this image match the backend's _load_corrected_reference() output.
    """
    try:
        img, _, _ = await asyncio.to_thread(_load_corrected_reference)
        _, buffer = await asyncio.to_thread(cv2.imencode, ".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        return Response(content=buffer.tobytes(), media_type="image/jpeg")
    except FileNotFoundError:
        return JSONResponse({"error": "No reference image found"}, status_code=404)
    except Exception as e:
        logger.error(f"Error generating corrected reference image: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@router.get(
    "/api/roi/reference-image",
    tags=["ROI Setup"],
    summary="Get reference image",
    description="Serve the locally stored reference image for ROI drawing interface",
)
async def get_roi_reference_image():
    """Serve the locally stored reference image."""
    reference_path = REFERENCE_PATH

    if not reference_path.exists():
        return JSONResponse(
            {"success": False, "message": "Reference image not found. Click 'Reload' to fetch it."}, status_code=404
        )

    return FileResponse(reference_path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.get(
    "/api/roi/config",
    tags=["ROI Setup"],
    summary="Get ROI configuration",
    description="Get the current ROI configuration (rotation, markers, digits, analogs)",
)
async def get_roi_config():
    """Get the current ROI configuration."""
    service = watermeter_service.get_service()
    try:
        # A YAML alias in a file edited by hand can bring a secret into this section
        detection = config_utils.redact(service.config).get("detection") or {}
    except config_utils.SecretError as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=500)
    return JSONResponse(
        {
            "fisheye_correction": detection.get("fisheye_correction"),
            "rotation": detection.get("rotation"),
            "tilt_x": detection.get("tilt_x"),
            "tilt_y": detection.get("tilt_y"),
            "markers": detection.get("markers"),
            "digits": detection.get("digits"),
            "analogs": detection.get("analogs"),
            "regions_to_check": regions_to_check(service.config),
            "reference_image": _reference_info(),
        }
    )


@router.post(
    "/api/roi/suggest-view",
    tags=["ROI Setup"],
    summary="Suggest the correction of the image",
    description="Calculate rotation, lens and tilt from the scale marks in the reference image. Nothing is saved",
)
async def suggest_view(request: SuggestionRequest):
    found = await _search("suggestion", _suggest, request.rotation)
    if isinstance(found, JSONResponse):
        return found
    message = [f"Calculated from {found.dials} dials.", *_about(found)]
    if found.direction_sure:
        message.append("Check that the digits are upright and level.")
    return JSONResponse(
        {
            "success": True,
            "rotation": found.rotation,
            "fisheye_correction": found.lens,
            "tilt_x": found.tilt_x,
            "tilt_y": found.tilt_y,
            "direction_sure": found.direction_sure,
            "message": " ".join(message),
        }
    )


@router.post(
    "/api/roi/find-regions",
    tags=["ROI Setup"],
    summary="Find digits, dials and markers",
    description="Calculate the correction and search the reference image with it. Nothing is saved",
)
async def find_regions_route(request: RegionsRequest):
    answer = await _search("result", _find_regions, request)
    return answer if isinstance(answer, JSONResponse) else JSONResponse({"success": True, **answer})


@router.post(
    "/api/roi/view",
    tags=["ROI Setup"],
    summary="Save the correction of the image",
    description="Save rotation, lens and tilt in one step. Saved regions move along or have to be checked",
)
async def save_view(submission: ViewSubmission):
    regions = await _change(_view_values(submission))
    if isinstance(regions, JSONResponse):
        return regions
    message = {
        MOVED: "Correction saved. The regions were moved along with the image. Check that they fit.",
        TO_CHECK: "Correction saved. Check the regions.",
    }.get(regions, "Correction saved.")
    return JSONResponse({"success": True, "message": message, "regions": regions})


@router.post(
    "/api/roi/setup",
    tags=["ROI Setup"],
    summary="Save the correction and the regions together",
    description="Save what was found by find-regions in one step. What is null stays as it is",
)
async def save_setup(submission: SetupSubmission):
    regions = {name: getattr(submission, name) for name in REGIONS}
    regions = {name: [region.rounded() for region in found] for name, found in regions.items() if found is not None}
    if submission.view is None and not regions:
        return JSONResponse({"success": False, "message": "There is nothing to save."}, status_code=422)
    values = _view_values(submission.view) if submission.view else {}
    kept = await _change(values, regions, submission.mark)
    if isinstance(kept, JSONResponse):
        return kept
    message = "Saved. Check the regions that you kept." if kept == TO_CHECK else "Saved."
    return JSONResponse({"success": True, "message": message, "regions": kept})


@router.post(
    "/api/roi/rotation",
    tags=["ROI Setup"],
    summary="Save rotation",
    description="Save image rotation angle to configuration",
)
async def save_rotation(submission: RotationSubmission):
    """Save rotation value to config."""
    try:
        await change_view({"rotation": round(submission.rotation, 4)})

        logger.info(f"Rotation saved: {submission.rotation}")

        return JSONResponse({"success": True, "message": f"Rotation saved: {submission.rotation}"})

    except ImpossibleView as e:  # with the saved tilt
        return JSONResponse({"success": False, "message": f"Not saved. {e}"}, status_code=422)
    except Exception as e:
        logger.error(f"Error saving rotation: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.delete(
    "/api/roi/rotation",
    tags=["ROI Setup"],
    summary="Delete rotation",
    description="Remove rotation configuration (reset to 0 degrees)",
)
async def delete_rotation():
    """Delete rotation value from config."""
    try:
        await change_view({"rotation": None})

        logger.info("Rotation deleted")

        return JSONResponse({"success": True, "message": "Rotation deleted"})

    except ImpossibleView as e:  # with the saved tilt
        return JSONResponse({"success": False, "message": f"Not saved. {e}"}, status_code=422)
    except Exception as e:
        logger.error(f"Error deleting rotation: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post("/api/roi/fisheye", tags=["ROI Setup"], summary="Save fisheye correction")
async def save_fisheye(submission: FisheyeSubmission):
    """Save fisheye correction coefficient to config."""
    try:
        await change_view({"fisheye_correction": round(submission.fisheye_correction, 4)})

        logger.info(f"Fisheye correction saved: {submission.fisheye_correction}")
        return JSONResponse({"success": True, "message": f"Fisheye correction saved: {submission.fisheye_correction}"})

    except ImpossibleView as e:  # with the saved tilt
        return JSONResponse({"success": False, "message": f"Not saved. {e}"}, status_code=422)
    except Exception as e:
        logger.error(f"Error saving fisheye correction: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.delete("/api/roi/fisheye", tags=["ROI Setup"], summary="Delete fisheye correction")
async def delete_fisheye():
    """Remove fisheye correction from config."""
    try:
        await change_view({"fisheye_correction": None})

        logger.info("Fisheye correction deleted")
        return JSONResponse({"success": True, "message": "Fisheye correction deleted"})

    except ImpossibleView as e:  # with the saved tilt
        return JSONResponse({"success": False, "message": f"Not saved. {e}"}, status_code=422)
    except Exception as e:
        logger.error(f"Error deleting fisheye correction: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post("/api/roi/fisheye-preview", tags=["ROI Setup"], summary="Preview fisheye correction")
async def fisheye_preview(submission: FisheyeSubmission):
    """Return the reference image with fisheye correction and rotation applied as JPEG.

    Applies both fisheye correction and rotation so the preview matches the actual pipeline output.
    """
    rotation = 0.0
    if submission.include_rotation:  # skipped while the rotation itself is adjusted
        rotation = (watermeter_service.get_service().config.get("detection") or {}).get("rotation") or 0
    return await asyncio.to_thread(_preview, View(lens=submission.fisheye_correction, rotation=rotation))


@router.post("/api/roi/correction-preview", tags=["ROI Setup"], summary="Preview image corrections")
async def correction_preview(submission: ViewSubmission):
    """Return the reference image with lens correction, tilt and rotation applied as preview.

    Uses the provided values directly (not from config) so the frontend can
    preview adjustments before saving.
    """
    return await asyncio.to_thread(_preview, _view_of(submission))


@router.post(
    "/api/roi/markers",
    tags=["ROI Setup"],
    summary="Save alignment markers",
    description="Save marker box coordinates to config and extract marker reference images",
)
async def save_markers(submission: MarkersSubmission):
    """Save marker boxes to config and extract marker images."""
    try:
        img, height, width = _load_corrected_reference()

        # Extract and save marker images
        data_path = Path("/data")
        markers_data = []

        for i, marker in enumerate(submission.markers):
            # Convert normalized coords to pixels
            px_x = int(marker.x * width)
            px_y = int(marker.y * height)
            px_w = int(marker.width * width)
            px_h = int(marker.height * height)

            # Clamp to image bounds
            px_x = max(0, min(px_x, width - 1))
            px_y = max(0, min(px_y, height - 1))
            px_w = min(px_w, width - px_x)
            px_h = min(px_h, height - px_y)

            # Extract ROI
            roi = img[px_y : px_y + px_h, px_x : px_x + px_w]

            # Save marker image
            marker_path = data_path / f"marker_{i + 1}.jpg"
            cv2.imwrite(str(marker_path), roi)

            markers_data.append(
                {
                    "x": round(marker.x, 4),
                    "y": round(marker.y, 4),
                    "width": round(marker.width, 4),
                    "height": round(marker.height, 4),
                }
            )

        # Save to config
        def _update(config):
            if "detection" not in config:
                config["detection"] = {}
            config["detection"]["markers"] = markers_data
            region_checked(config, "markers")

        await update_running_config(_update, _apply_markers)

        logger.info(f"Markers saved: {len(markers_data)} markers")

        return JSONResponse({"success": True, "message": f"Saved {len(markers_data)} markers"})

    except Exception as e:
        logger.error(f"Error saving markers: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.delete(
    "/api/roi/markers",
    tags=["ROI Setup"],
    summary="Delete markers",
    description="Delete all marker configurations and reference images",
)
async def delete_markers():
    """Delete markers from config."""
    try:
        marker_count = 0

        def _update(config):
            nonlocal marker_count  # for the images to delete
            marker_count = len(config.get("detection", {}).get("markers") or [])
            if "detection" in config and "markers" in config["detection"]:
                del config["detection"]["markers"]
                region_checked(config, "markers")

        await update_running_config(_update, _apply_markers)

        # Delete marker images
        for i in range(1, marker_count + 1):
            marker_path = Path(f"/data/marker_{i}.jpg")
            if marker_path.exists():
                marker_path.unlink()

        logger.info("Markers deleted")

        return JSONResponse({"success": True, "message": "Markers deleted"})

    except Exception as e:
        logger.error(f"Error deleting markers: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/roi/marker-image/{marker_id}",
    tags=["ROI Setup"],
    summary="Get marker image",
    description="Serve a specific marker reference image by ID",
)
async def get_marker_image(marker_id: int):
    """Serve a marker image."""
    marker_path = Path(f"/data/marker_{marker_id}.jpg")

    if not marker_path.exists():
        return JSONResponse({"success": False, "message": f"Marker {marker_id} image not found"}, status_code=404)

    return FileResponse(marker_path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post(
    "/api/roi/digits",
    tags=["ROI Setup"],
    summary="Save digit ROIs",
    description="Save digit region coordinates to config and extract digit preview images",
)
async def save_digits(submission: DigitsSubmission):
    """Save digit ROIs to config and extract digit images."""
    try:
        img, height, width = _load_corrected_reference()

        # Extract and save digit images
        data_path = Path("/data")
        rois_data = []

        for i, roi in enumerate(submission.rois):
            px_x = int(roi.x * width)
            px_y = int(roi.y * height)
            px_w = int(roi.width * width)
            px_h = int(roi.height * height)

            px_x = max(0, min(px_x, width - 1))
            px_y = max(0, min(px_y, height - 1))
            px_w = min(px_w, width - px_x)
            px_h = min(px_h, height - px_y)

            roi_img = img[px_y : px_y + px_h, px_x : px_x + px_w]

            digit_path = data_path / f"digit_{i + 1}.jpg"
            cv2.imwrite(str(digit_path), roi_img)

            rois_data.append(
                {
                    "x": round(roi.x, 4),
                    "y": round(roi.y, 4),
                    "width": round(roi.width, 4),
                    "height": round(roi.height, 4),
                }
            )

        # Save to config
        def _update(config):
            if "detection" not in config:
                config["detection"] = {}
            config["detection"]["digits"] = {"count": submission.count, "rois": rois_data}
            region_checked(config, "digits")

        await update_running_config(_update)

        logger.info(f"Digits saved: {submission.count} digits")

        return JSONResponse({"success": True, "message": f"Saved {submission.count} digit ROIs"})

    except Exception as e:
        logger.error(f"Error saving digits: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.delete(
    "/api/roi/digits",
    tags=["ROI Setup"],
    summary="Delete digit ROIs",
    description="Delete all digit ROI configurations and preview images",
)
async def delete_digits():
    """Delete digit ROIs from config."""
    try:
        count = 0

        def _update(config):
            nonlocal count  # for the images to delete
            if "detection" in config and "digits" in config["detection"]:
                count = config["detection"]["digits"].get("count", 0)
                del config["detection"]["digits"]
                region_checked(config, "digits")

        await update_running_config(_update)

        for i in range(1, count + 1):
            digit_path = Path(f"/data/digit_{i}.jpg")
            if digit_path.exists():
                digit_path.unlink()

        logger.info("Digits deleted")

        return JSONResponse({"success": True, "message": "Digits deleted"})

    except Exception as e:
        logger.error(f"Error deleting digits: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/roi/digit-image/{digit_id}",
    tags=["ROI Setup"],
    summary="Get digit preview image",
    description="Serve a specific digit preview image by ID",
)
async def get_digit_image(digit_id: int):
    """Serve a digit image."""
    digit_path = Path(f"/data/digit_{digit_id}.jpg")

    if not digit_path.exists():
        return JSONResponse({"success": False, "message": f"Digit {digit_id} image not found"}, status_code=404)

    return FileResponse(digit_path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post(
    "/api/roi/digit-preview",
    tags=["ROI Setup"],
    summary="Preview digit inference",
    description="Run inference on a single digit ROI and return the prediction for validation",
)
async def preview_digit_inference(submission: PreviewRequest):
    """Run inference on a single ROI and return the prediction."""
    try:
        img, height, width = await asyncio.to_thread(_load_corrected_reference, submission.view)

        px_x = int(submission.x * width)
        px_y = int(submission.y * height)
        px_w = int(submission.width * width)
        px_h = int(submission.height * height)

        px_x = max(0, min(px_x, width - 1))
        px_y = max(0, min(px_y, height - 1))
        px_w = min(px_w, width - px_x)
        px_h = min(px_h, height - px_y)

        roi_img = img[px_y : px_y + px_h, px_x : px_x + px_w]

        # Encode the cropped ROI image
        _, buffer = cv2.imencode(".jpg", roi_img)
        image_base64 = base64.b64encode(buffer).decode("utf-8")

        # Check if digits model is available
        if get_inference_service().get_classifier("digits") is None:
            return JSONResponse({"success": True, "no_model": True, "image_base64": image_base64})

        # Run inference
        inference_result = await recognize_image(get_inference_service(), "digits", bytes(buffer))
        prediction = inference_result["class"]
        confidence = inference_result["confidence"]

        return JSONResponse(
            {"success": True, "prediction": prediction, "confidence": confidence, "image_base64": image_base64}
        )

    except Exception as e:
        logger.error(f"Error in digit preview: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/roi/analogs",
    tags=["ROI Setup"],
    summary="Save analog dial ROIs",
    description="Save analog dial region coordinates to config and extract preview images",
)
async def save_analogs(submission: AnalogsSubmission):
    """Save analog ROIs to config and extract analog images."""
    try:
        img, height, width = _load_corrected_reference()

        data_path = Path("/data")
        rois_data = []

        for i, roi in enumerate(submission.rois):
            px_x = int(roi.x * width)
            px_y = int(roi.y * height)
            px_w = int(roi.width * width)
            px_h = int(roi.height * height)

            px_x = max(0, min(px_x, width - 1))
            px_y = max(0, min(px_y, height - 1))
            px_w = min(px_w, width - px_x)
            px_h = min(px_h, height - px_y)

            roi_img = img[px_y : px_y + px_h, px_x : px_x + px_w]

            analog_path = data_path / f"analog_{i + 1}.jpg"
            cv2.imwrite(str(analog_path), roi_img)

            rois_data.append(
                {
                    "x": round(roi.x, 4),
                    "y": round(roi.y, 4),
                    "width": round(roi.width, 4),
                    "height": round(roi.height, 4),
                }
            )

        def _update(config):
            if "detection" not in config:
                config["detection"] = {}
            config["detection"]["analogs"] = {"count": submission.count, "rois": rois_data}
            region_checked(config, "analogs")

        await update_running_config(_update)

        logger.info(f"Analogs saved: {submission.count} analogs")

        return JSONResponse({"success": True, "message": f"Saved {submission.count} analog ROIs"})

    except Exception as e:
        logger.error(f"Error saving analogs: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.delete(
    "/api/roi/analogs",
    tags=["ROI Setup"],
    summary="Delete analog dial ROIs",
    description="Delete all analog dial ROI configurations and preview images",
)
async def delete_analogs():
    """Delete analog ROIs from config."""
    try:
        count = 0

        def _update(config):
            nonlocal count  # for the images to delete
            if "detection" in config and "analogs" in config["detection"]:
                count = config["detection"]["analogs"].get("count", 0)
                del config["detection"]["analogs"]
                region_checked(config, "analogs")

        await update_running_config(_update)

        for i in range(1, count + 1):
            analog_path = Path(f"/data/analog_{i}.jpg")
            if analog_path.exists():
                analog_path.unlink()

        logger.info("Analogs deleted")

        return JSONResponse({"success": True, "message": "Analogs deleted"})

    except Exception as e:
        logger.error(f"Error deleting analogs: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/roi/analog-image/{analog_id}",
    tags=["ROI Setup"],
    summary="Get analog dial preview image",
    description="Serve a specific analog dial preview image by ID",
)
async def get_analog_image(analog_id: int):
    """Serve an analog image."""
    analog_path = Path(f"/data/analog_{analog_id}.jpg")

    if not analog_path.exists():
        return JSONResponse({"success": False, "message": f"Analog {analog_id} image not found"}, status_code=404)

    return FileResponse(analog_path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post(
    "/api/roi/analog-preview",
    tags=["ROI Setup"],
    summary="Preview analog dial inference",
    description="Run inference on a single analog dial ROI and return the prediction for validation",
)
async def preview_analog_inference(submission: PreviewRequest):
    """Run inference on a single analog ROI and return the prediction."""
    try:
        img, height, width = await asyncio.to_thread(_load_corrected_reference, submission.view)

        px_x = int(submission.x * width)
        px_y = int(submission.y * height)
        px_w = int(submission.width * width)
        px_h = int(submission.height * height)

        px_x = max(0, min(px_x, width - 1))
        px_y = max(0, min(px_y, height - 1))
        px_w = min(px_w, width - px_x)
        px_h = min(px_h, height - px_y)

        roi_img = img[px_y : px_y + px_h, px_x : px_x + px_w]

        # Encode the cropped ROI image
        _, buffer = cv2.imencode(".jpg", roi_img)
        image_base64 = base64.b64encode(buffer).decode("utf-8")

        # Check if arrows model is available
        reader = get_inference_service().get_classifier("arrows")
        if reader is None:
            return JSONResponse({"success": True, "no_model": True, "image_base64": image_base64})

        # Run inference
        inference_result = await recognize_image(get_inference_service(), "arrows", bytes(buffer))
        prediction = inference_result["class"]
        confidence = inference_result["confidence"]

        answer = {"success": True, "prediction": prediction, "confidence": confidence, "image_base64": image_base64}
        if isinstance(reader, (CalibratedArrowDetector, OpenCVArrowDetector)):
            answer["no_needle"] = lacks_needle(roi_img, reader.hue_ranges, reader.saturation_min, reader.value_min)
        return JSONResponse(answer)

    except Exception as e:
        logger.error(f"Error in analog preview: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)
