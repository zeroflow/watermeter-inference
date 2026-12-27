"""Label management routes: next image, submit label, delete image, undo."""

import asyncio
import base64
import logging
import re
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import label_files, watermeter_service
from ..image_filter import dial_class

logger = logging.getLogger(__name__)

router = APIRouter()


class LabelSubmission(BaseModel):
    filename: str
    model_type: str
    label: str


class DeleteSubmission(BaseModel):
    filename: str
    model_type: str


class UndoStep(BaseModel):
    """The ``undo`` object from the answer to a label or a deletion."""

    type: str
    name: str
    stored: str
    label: str | None
    helper: str | None
    digest: str


def _training_path() -> Path:
    config = watermeter_service.get_service().config
    return Path(config.get("low_confidence", {}).get("save_path", "/training"))


async def _run(action: str, function: Callable, *args, **kwargs):
    """Run file work in a thread. Returns its result, or an error answer that names no server path."""
    try:
        return await asyncio.to_thread(function, _training_path(), *args, **kwargs)
    except label_files.InvalidRequest as e:
        status, message = 400, str(e)
    except label_files.ImageNotFound as e:
        status, message = 404, str(e)
    except label_files.UndoConflict as e:
        status, message = 409, str(e)
    except Exception as e:
        logger.error(f"Error: could not {action}: {e}", exc_info=True)
        status, message = 500, f"Could not {action}. The container log has the reason."
    return JSONResponse({"success": False, "message": message}, status_code=status)


async def _publish_counts() -> None:
    """Update the training counts in Home Assistant."""
    try:
        await asyncio.to_thread(watermeter_service.get_service().publish_training_stats)
    except Exception:
        pass  # Non-critical: the periodic loop will catch up


@router.get(
    "/api/label/next-image",
    tags=["Labeling"],
    summary="Get next unlabeled image",
    description="Get the next unlabeled image from input folders, prioritizing digits over arrows. Images in "
    f"`exclude` come last; only the last {label_files.MAX_EXCLUDED} count. `filename` asks for one image",
)
async def get_next_unlabeled_image(
    exclude: list[str] = Query(default=[]), filename: str | None = None, model_type: str | None = None
):
    """Get the next unlabeled image, prioritizing digits over arrows."""
    found = await _run("load the image", label_files.next_image, exclude, filename, model_type)
    if isinstance(found, JSONResponse):
        return found
    if found is None:
        return JSONResponse({"has_images": False, "message": "No unlabeled images available"})
    model_type, name, image, helper, remaining = found

    # Parse _label=X hint from filename stem (e.g. img001_label=5.jpg -> "5", dial_label=4.5.jpg -> "4.5")
    label_hint_match = re.search(r"_label=([^_.]+(?:\.\d+)?)", Path(name).stem)

    label_hint = label_hint_match.group(1) if label_hint_match else None
    if label_hint and model_type == "arrows":
        label_hint = dial_class(label_hint)  # the name keeps the exact reading, the class is cut off

    response_data = {
        "has_images": True,
        "filename": name,
        "model_type": model_type,
        "image_base64": base64.b64encode(image).decode("utf-8"),
        "label_hint": label_hint,
        "remaining": {**remaining, "total": sum(remaining.values())},
    }
    if helper:
        response_data["next_image_base64"] = base64.b64encode(helper).decode("utf-8")
    return JSONResponse(response_data)


@router.post(
    "/api/label/submit",
    tags=["Labeling"],
    summary="Submit label",
    description="Submit a label for an image and move it to the appropriate ground truth folder. "
    "The `undo` object of the answer takes it back",
)
async def submit_label(submission: LabelSubmission):
    """Submit a label and move the image to the ground truth folder."""
    step = await _run(
        "save the label", label_files.label_image, submission.model_type, submission.filename, submission.label
    )
    if isinstance(step, JSONResponse):
        return step
    await _publish_counts()
    label = step["label"]
    return JSONResponse({"success": True, "message": f"Image labeled as {label}", "label": label, "undo": step})


@router.post(
    "/api/label/delete",
    tags=["Labeling"],
    summary="Delete unusable image",
    description="Delete an image that is unusable or garbage (not suitable for training). It can be restored with "
    "the `undo` object of the answer until the next label or deletion",
)
async def delete_image(submission: DeleteSubmission):
    """Delete an image (garbage/unusable)."""
    step = await _run("delete the image", label_files.delete_image, submission.model_type, submission.filename)
    if isinstance(step, JSONResponse):
        return step
    return JSONResponse({"success": True, "message": f"Image deleted: {submission.filename}", "undo": step})


@router.post(
    "/api/label/undo",
    tags=["Labeling"],
    summary="Undo the last label or deletion",
    description="Make an image unlabeled again, with its helper image. Takes the `undo` object of the last answer. "
    "409 if its files were changed in the meantime; nothing is moved then",
)
async def undo_step(step: UndoStep):
    """Take the last label or deletion back."""
    failed = await _run("undo the last step", label_files.undo, step.model_dump())
    if failed is not None:
        return failed
    await _publish_counts()
    return JSONResponse({"success": True, "message": "Image restored", "filename": step.name, "model_type": step.type})
