"""What the pages say about the position of the camera, and the answer of the owner."""

import asyncio
import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import watermeter_service
from ..arrow_calibration import load_picture
from ..calibrated_arrows import calibration_path
from ..camera_position import get_camera_position
from ..json_files import cause

logger = logging.getLogger(__name__)

router = APIRouter()

QUESTIONS = {
    "shifted": "The new image is shifted against the earlier one.",
    "unknown": "The new image could not be compared with the earlier one.",
}


def _why_outdated(config: dict) -> str:
    """Why the stored calibration does not fit the picture. Nothing without a calibration."""
    camera = get_camera_position()
    try:
        made_for = load_picture(calibration_path(config))
    except ValueError:
        return ""
    return camera.mismatch(made_for, camera.picture(config)) if made_for else ""


def _plural(number: int) -> str:
    return "1 collected image" if number == 1 else f"{number} collected images"


def camera_summary(service) -> dict:
    """What there is to say: ``state`` is "ok", "question", "moved", "shifted" or "settings". Blocks."""
    camera, session, config = get_camera_position(), service.calibration_session, service.config
    summary = {"state": "ok", "view": camera.view, "title": "", "text": ""}
    if (config.get("images") or {}).get("process_separate", False):
        return summary
    question = camera.question
    if question:
        text = (
            f"{QUESTIONS.get(question['reason'], QUESTIONS['unknown'])} The dials are read without the calibration "
            "until it is made again. Collected images can only be used for that if the camera is where it was. "
            "Your answer deletes nothing."
        )
        return {**summary, "state": "question", "title": "Was the camera moved?", "text": text}
    if (config.get("inference") or {}).get("arrows_mode") != "calibrated":
        return summary  # nothing that is in use depends on it

    outdated, images, usable = _why_outdated(config), session.frames_on_disk(), session.frames_usable
    enough = usable and images >= session.status()["min_frames"]
    if session.progress == "collecting":
        step = "Images for a new one are being collected."
    elif session.progress == "running":
        step = "A new one is being calculated."
    elif enough:
        step = "Check the boxes of the dials, then calibrate again. The collected images can be used."
    else:
        step = "Check the boxes of the dials, then collect new images."

    if outdated == "moved" or (images and not usable):
        old = [name for name, is_old in (("the calibration", outdated), (_plural(images), images and not usable)) if is_old]
        verb = "belong" if len(old) > 1 or (not outdated and images > 1) else "belongs"
        subject = " and ".join(old)
        text = f"{subject[0].upper()}{subject[1:]} {verb} to the earlier position and {'are' if verb == 'belong' else 'is'} not used."
        return {**summary, "state": "moved", "title": "The camera was moved.", "text": f"{text} {step}"}
    if outdated in ("shifted", "settings"):
        title = "The image has shifted a little." if outdated == "shifted" else "Rotation, lens or tilt were changed."
        return {**summary, "state": outdated, "title": title, "text": f"The calibration does not fit any more. {step}"}
    return summary


class CameraAnswer(BaseModel):
    """Was the camera moved?"""

    moved: bool
    view: str = Field(..., description="The view the question was about, from GET /api/camera-position")


@router.get(
    "/api/camera-position",
    tags=["Calibration"],
    summary="Was the camera moved?",
    description="Whether the calibration and the collected images belong to the present reference image",
)
async def camera_position():
    try:
        summary = await asyncio.to_thread(camera_summary, watermeter_service.get_service())
    except Exception as e:
        logger.error(f"The position of the camera cannot be shown: {e}")
        return JSONResponse({"success": False, "message": cause(e)}, status_code=500)
    return JSONResponse({"success": True, "camera": summary})


@router.post("/api/camera-position/answer", tags=["Calibration"], summary="Say whether the camera was moved")
async def answer_camera_position(answer: CameraAnswer):
    service = watermeter_service.get_service()
    try:
        taken = await asyncio.to_thread(get_camera_position().answer, answer.moved, answer.view)
    except OSError as e:
        logger.error(f"The answer about the camera was not saved: {cause(e)}")
        return JSONResponse({"success": False, "message": cause(e)}, status_code=500)
    await asyncio.to_thread(service.calibration_session.camera_changed)
    summary = await asyncio.to_thread(camera_summary, service)
    if not taken:
        message = "This question is not open any more. The page shows the present state"
        return JSONResponse({"success": False, "message": message, "camera": summary}, status_code=409)
    logger.info(f"The owner says that the camera was {'' if answer.moved else 'not '}moved")
    return JSONResponse({"success": True, "camera": summary})
