"""Labelling archived dial images by the calibration: start, stop, state and deletion."""

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .. import watermeter_service
from ..archive_labels import (
    MAX_FRAMES,
    DialReader,
    NotCalibrated,
    delete_marked,
    frames_since_move,
    get_archive_labels,
    marked_images,
)
from ..job_guard import JobRefused
from ..json_files import cause
from ..training_manager import get_training_manager
from .calibration import calibration_runs

logger = logging.getLogger(__name__)

router = APIRouter()


def _training_folder(config: dict) -> Path:
    return Path(config.get("low_confidence", {}).get("save_path", "/training"))


def _refused(e: JobRefused) -> JSONResponse:
    return JSONResponse({"success": False, "message": str(e)}, status_code=e.status_code)


def _refuse_during_training() -> None:
    """Without an await between this and the reservation, no training can start in between."""
    if get_training_manager().busy:
        raise JobRefused("A training or benchmark is running. Try again when it is finished", 409)


@router.post(
    "/api/training-data/calibrated/start",
    tags=["Training Data"],
    summary="Label archived dial images by the calibration",
    description="Works through the raw archive in the background. Dials that contradict the next faster one are left out",
)
async def start_labelling():
    service = watermeter_service.get_service()
    try:
        if calibration_runs(service):
            raise JobRefused("The dials are being calibrated. Try again when that is finished", 409)
        _refuse_during_training()
        get_archive_labels().reserve("run")
        await asyncio.to_thread(
            get_archive_labels().start,
            service.config,
            _training_folder(service.config),
            lambda: service.processing_lock.locked() or calibration_runs(service),
        )
    except JobRefused as e:
        return _refused(e)
    except Exception as e:
        logger.error(f"Labelling by the calibration was not started: {e}")
        return JSONResponse({"success": False, "message": cause(e)}, status_code=500)
    return JSONResponse({"success": True})


@router.post("/api/training-data/calibrated/stop", tags=["Training Data"], summary="Stop labelling archived images")
async def stop_labelling():
    if not get_archive_labels().stop():
        return JSONResponse({"success": False, "message": "No run is in progress"}, status_code=409)
    return JSONResponse({"success": True})


def _stock(config: dict) -> dict:
    """What is there while no run is in progress. Blocks."""
    problem, calibrate, made = None, False, None
    try:
        made = DialReader(config).time
    except NotCalibrated as e:
        problem, calibrate = str(e), True
    except JobRefused as e:
        problem = str(e)
    times = [time for _, time in marked_images(_training_folder(config))]
    usable, earlier = frames_since_move(config)
    return {
        "archived": len(usable),
        "earlier": earlier,
        "images": len(times),
        "outdated": sum(time != made for time in times),
        "problem": problem,
        "calibrate": calibrate,
    }


@router.get(
    "/api/training-data/calibrated/status",
    tags=["Training Data"],
    summary="State of labelling by the calibration",
    description="Progress of the run and result of the last one; without a run also the number of images",
)
async def labelling_status():
    status = get_archive_labels().status()
    try:
        stock = None if status["running"] else await asyncio.to_thread(_stock, watermeter_service.get_service().config)
    except Exception as e:
        logger.error(f"The images labelled by the calibration cannot be counted: {e}")
        return JSONResponse({"success": False, "message": cause(e)}, status_code=500)
    return JSONResponse({"success": True, "limit": MAX_FRAMES, **status, "stock": stock})


@router.delete(
    "/api/training-data/calibrated",
    tags=["Training Data"],
    summary="Delete the images labelled by the calibration",
    description="Images that a person labelled, uploaded or generated stay",
)
async def delete_labelled():
    training = _training_folder(watermeter_service.get_service().config)
    try:
        _refuse_during_training()
        with get_archive_labels().reserved("delete"):
            deleted = await asyncio.to_thread(delete_marked, training)
    except JobRefused as e:
        return _refused(e)
    except OSError as e:
        logger.error(f"Images labelled by the calibration were not deleted: {e}")
        return JSONResponse({"success": False, "message": cause(e)}, status_code=500)
    return JSONResponse({"success": True, "deleted": deleted})
