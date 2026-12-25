"""Core service routes: status, trigger, reset, training submission."""

import asyncio
import base64
import logging
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, field_validator

from .. import watermeter_service
from ..app import safe_subpath
from ..inference import get_inference_service
from ..job_guard import MANUAL_READING, JobRefused, get_job_guard

logger = logging.getLogger(__name__)

router = APIRouter()

# prevent fire-and-forget tasks from being garbage-collected
_background_tasks: set = set()


def _create_background_task(coro):
    """Create an asyncio task and prevent it from being garbage-collected."""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


class TrainingSubmission(BaseModel):
    """Request model for training submissions."""

    id: str
    image_base64: str
    model: str
    next_image_base64: Optional[str] = None  # Optional: next dial image for annotation help

    @field_validator("id")
    @classmethod
    def validate_id(cls, v):
        if not re.match(r"^[a-zA-Z0-9_\-]+$", v):
            raise ValueError("id must contain only alphanumeric characters, underscores, and hyphens")
        return v


class SetValueRequest(BaseModel):
    """Request model for manually setting the meter value (BL-15)."""

    value: float


@router.get(
    "/api/status",
    tags=["Status & Reading"],
    summary="Get meter status",
    description="Get current meter reading, processing state, and system status as JSON",
)
async def get_status():
    """Get current status as JSON."""
    service = watermeter_service.get_service()
    service.refresh_health()
    state = dict(service.current_state)
    state.pop("request", None)  # Remove if leaked from TemplateResponse context
    return JSONResponse(state)


@router.get(
    "/api/accepted-reading",
    tags=["Status & Reading"],
    summary="Get the accepted reading",
    description="The value that the next reading is checked against, with one decimal per dial. "
    "value is null if no reading was accepted yet, pending tells that the value still waits for a confirmation",
)
async def get_accepted_reading():
    """The value a correction replaces, written as on Home."""
    view = watermeter_service.get_service().reading_view()
    return JSONResponse(
        {
            "value": view.value_text,
            "decimals": sum(column.decimal for column in view.columns),
            "unit": view.unit,
            "pending": view.pending,
        }
    )


@router.post(
    "/api/trigger",
    tags=["Status & Reading"],
    summary="Trigger reading",
    description="Manually trigger a new meter reading cycle",
)
async def trigger_reading():
    """Manually trigger a new reading."""
    if not get_inference_service().models_loaded:
        return HTMLResponse(
            '<span class="error">No inference models loaded. Train or import models first.</span>',
            status_code=503,
        )

    service = watermeter_service.get_service()

    try:
        get_job_guard().start(
            MANUAL_READING, "A reading is already running", busy=bool(service.current_state["processing"])
        )
    except JobRefused as e:
        return HTMLResponse(f'<span class="warning">{e}</span>', status_code=e.status_code, headers=e.headers)

    # Start processing in background
    _create_background_task(service.process_reading())

    return HTMLResponse('<span class="success">Reading triggered</span>')


def _not_stored(done: str, error: str, **details) -> JSONResponse:
    """The change is used, but a restart undoes it. An error, because a script would not notice a warning."""
    message = (
        f"{done}, but this could not be stored: {error}. It applies now and is lost at a restart, "
        "unless it can be stored after one of the next readings."
    )
    return JSONResponse({"success": False, "applied": True, "message": message, **details}, status_code=500)


@router.post(
    "/api/reset",
    tags=["Status & Reading"],
    summary="Reset previous value",
    description="Forget the stored meter value after the meter was replaced. Answers after a running reading. "
    "500 with applied: true means that the reset is used but could not be stored",
)
async def reset_previous_value():
    """Reset the previous value."""
    service = watermeter_service.get_service()
    await service.reset_previous_value()
    if service.storage_error:
        return _not_stored("The value was reset", service.storage_error)
    return JSONResponse({"message": "Previous value reset successfully"})


@router.post(
    "/api/set-value",
    tags=["Status & Reading"],
    summary="Set meter value manually",
    description="Manually set the meter value (e.g., after physical meter replacement or correction). "
    "Answers after a running reading. 500 with applied: true means that the value is used but could not be stored",
)
async def set_value(request: SetValueRequest):
    """Manually set the meter value (BL-15)."""
    if request.value < 0:
        return JSONResponse({"success": False, "message": "Value must be >= 0"}, status_code=400)
    if math.isnan(request.value) or math.isinf(request.value):
        return JSONResponse({"success": False, "message": "Value must be a finite number"}, status_code=400)
    if request.value >= 1_000_000:
        return JSONResponse({"success": False, "message": "Value must be less than 1,000,000"}, status_code=400)

    service = watermeter_service.get_service()
    mqtt_published = await service.set_manual_value(request.value)
    message = f"Meter set to {request.value:.4f} m\u00b3"
    details = {"value": round(request.value, 4), "mqtt_published": mqtt_published}
    if service.storage_error:
        return _not_stored(message, service.storage_error, **details)
    return JSONResponse({"success": True, "message": message, **details})


@router.post(
    "/api/toggle-ha-publish",
    tags=["Status & Reading"],
    summary="Toggle Home Assistant publishing",
    description="Enable or disable MQTT publishing to Home Assistant",
)
async def toggle_ha_publish(enabled: bool):
    """Toggle Home Assistant MQTT publishing."""
    service = watermeter_service.get_service()
    service.toggle_ha_publish(enabled)
    status = "enabled" if enabled else "disabled"
    return JSONResponse({"message": f"Home Assistant publishing {status}"})


@router.post(
    "/api/submit-training",
    tags=["Status & Reading"],
    summary="Submit image for training",
    description="Submit a low-confidence reading image to the training input folder for later labeling",
)
async def submit_for_training(submission: TrainingSubmission):
    """Submit an image for manual training/correction."""
    try:
        service = watermeter_service.get_service()

        # Get save path from config
        save_path = service.config.get("low_confidence", {}).get("save_path", "/training/")

        # Create directory structure: save_path/{model}/
        model_dir = safe_subpath(Path(save_path), submission.model, "input")
        model_dir.mkdir(parents=True, exist_ok=True)

        # Decode base64 image
        image_data = base64.b64decode(submission.image_base64)

        # Create filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{submission.id}_{timestamp}.jpg"
        filepath = model_dir / filename

        # Save image
        with open(filepath, "wb") as f:
            f.write(image_data)

        logger.info(f"Training image saved: {filepath}")

        # Save next dial reference image if provided (for annotation help)
        if submission.next_image_base64:
            next_image_data = base64.b64decode(submission.next_image_base64)
            next_filename = f"{submission.id}_{timestamp}_next.jpg"
            next_filepath = model_dir / next_filename
            with open(next_filepath, "wb") as f:
                f.write(next_image_data)
            logger.info(f"Next dial reference image saved: {next_filepath}")

        return JSONResponse({"success": True, "message": f"Image saved: {filename}", "path": str(filepath)})

    except Exception as e:
        logger.error(f"Error submitting for training: {e}")
        return JSONResponse({"success": False, "message": f"Error saving: {str(e)}"}, status_code=500)


@router.get(
    "/api/confirmation/status",
    tags=["Status & Reading"],
    summary="Get confirmation status",
    description="Get the current pending confirmation status for critical reading changes",
)
async def confirmation_status():
    """Get the current pending confirmation status, if any."""
    service = watermeter_service.get_service()
    pending = service.get_confirmation_status()
    return JSONResponse(
        {
            "pending": pending is not None,
            "details": pending,
        }
    )
