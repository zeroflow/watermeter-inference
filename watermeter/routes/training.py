"""Training and benchmark routes."""

import asyncio
import logging
import re
from pathlib import Path
from typing import List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator

from ..body_limit import UPLOAD_PATH
from ..job_guard import TRAINING_START, ZIP_IMPORT, JobRefused, get_job_guard
from ..training_import import ImportRefused, import_zip
from ..training_manager import MAX_QUEUED_TRAININGS, TrainingQueueFull, get_training_manager

logger = logging.getLogger(__name__)

router = APIRouter()


class TrainingConfig(BaseModel):
    """Request model for training configuration."""

    model_type: str  # "digits" or "arrows"
    architecture: str  # e.g., "resnext50_32x4d"
    resolution: int  # e.g., 128
    seeds: List[int]  # e.g., [42, 67, 69]
    epochs: int = 20
    batch_size: int = 16
    step_size: float = 1.0  # For arrows only
    training_mode: str = "discrete"  # "discrete" or "continuous"
    notes: str = ""
    auto_benchmark: bool = True
    learning_rate: float = 3e-4
    architecture_display: str = ""  # Human-readable name (e.g., "ResNet-18")

    @field_validator("model_type")
    @classmethod
    def validate_model_type(cls, v):
        if v not in ("digits", "arrows"):
            raise ValueError("model_type must be 'digits' or 'arrows'")
        return v

    @field_validator("architecture")
    @classmethod
    def validate_architecture(cls, v):
        # Covers all names in timm. It becomes a part of folder names
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", v) or ".." in v:
            raise ValueError("architecture must be a model name of timm, for example resnet18")
        return v

    @field_validator("training_mode")
    @classmethod
    def validate_training_mode(cls, v):
        if v not in ("discrete", "continuous"):
            raise ValueError("training_mode must be 'discrete' or 'continuous'")
        return v

    @field_validator("learning_rate")
    @classmethod
    def validate_learning_rate(cls, v):
        if v <= 0:
            raise ValueError("learning_rate must be positive")
        if v > 1.0:
            raise ValueError("learning_rate must be <= 1.0")
        return v


@router.get(
    "/api/training/status",
    tags=["Training"],
    summary="Get training status",
    description="Get the status of active training job, benchmark job, and training queue",
)
async def get_training_status():
    """Get the status of the active training job, benchmark, and queue."""
    training_mgr = get_training_manager()
    training_status = training_mgr.get_training_status()
    benchmark_status = training_mgr.get_benchmark_status()
    queue = training_mgr.get_queue()

    return JSONResponse(
        {
            "training": training_status,
            "benchmark": benchmark_status,
            "queue": queue,
            "queue_limit": MAX_QUEUED_TRAININGS,
            "auto_benchmark_pending": len(training_mgr.auto_benchmark_pending),
        }
    )


@router.post(
    "/api/training/start",
    tags=["Training"],
    summary="Start training job",
    description="Start a new model training job or queue it if one is already running",
)
async def start_training(config: TrainingConfig):
    """Start a new training job or queue it if one is already running."""
    try:
        training_mgr = get_training_manager()
        result = training_mgr.start_training(
            config.dict(),
            before_start=lambda: get_job_guard().start(TRAINING_START, "A training is already running"),
        )

        return JSONResponse(
            {
                "success": True,
                "job_id": result["job_id"],
                "queued": result["queued"],
                "queue_position": result["queue_position"],
                "message": "Training queued" if result["queued"] else "Training started successfully",
            }
        )

    except JobRefused as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=e.status_code, headers=e.headers)
    except TrainingQueueFull as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=409)
    except Exception as e:
        logger.error(f"Error starting training: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/training/cancel",
    tags=["Training"],
    summary="Cancel training job",
    description="Cancel a running training job and optionally clear the training queue",
)
async def cancel_training(job_id: str, clear_queue: bool = True):
    """Cancel a running training job and optionally clear the queue."""
    try:
        training_mgr = get_training_manager()
        success = training_mgr.cancel_training(job_id, clear_queue=clear_queue)

        if success:
            return JSONResponse(
                {
                    "success": True,
                    "message": "Training cancellation requested" + (" (queue cleared)" if clear_queue else ""),
                }
            )
        else:
            return JSONResponse(
                {"success": False, "message": "Training job not found or already completed"}, status_code=404
            )

    except Exception as e:
        logger.error(f"Error cancelling training: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.delete(
    "/api/training/queue/{index}",
    tags=["Training"],
    summary="Remove item from queue",
    description="Remove a specific item from the training queue by index",
)
async def remove_from_queue(index: int):
    """Remove a specific item from the training queue."""
    try:
        training_mgr = get_training_manager()
        success = training_mgr.remove_from_queue(index)
        if success:
            return JSONResponse({"success": True, "message": "Removed from queue"})
        else:
            return JSONResponse({"success": False, "message": "Invalid queue index"}, status_code=404)
    except Exception as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=500)


@router.delete(
    "/api/training/queue",
    tags=["Training"],
    summary="Clear training queue",
    description="Clear the entire training queue (removes all queued jobs)",
)
async def clear_queue():
    """Clear the entire training queue."""
    try:
        training_mgr = get_training_manager()
        count = training_mgr.clear_queue()
        return JSONResponse({"success": True, "message": f"Removed {count} items from queue"})
    except Exception as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=500)


@router.post(
    "/api/benchmark/cancel",
    tags=["Benchmarking"],
    summary="Cancel benchmark job",
    description="Cancel a running benchmark job",
)
async def cancel_benchmark(job_id: str):
    """Cancel a running benchmark job."""
    try:
        training_mgr = get_training_manager()
        success = training_mgr.cancel_benchmark(job_id)

        if success:
            return JSONResponse({"success": True, "message": "Benchmark cancellation requested"})
        else:
            return JSONResponse(
                {"success": False, "message": "Benchmark job not found or already completed"}, status_code=404
            )

    except Exception as e:
        logger.error(f"Error cancelling benchmark: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/training/logs/{job_id}",
    tags=["Training"],
    summary="Get training logs",
    description="Get logs for a specific training job by job ID",
)
async def get_training_logs(job_id: str):
    """Get logs for a specific training job."""
    try:
        training_mgr = get_training_manager()
        logs = training_mgr.get_job_logs(job_id)

        return JSONResponse({"success": True, "logs": logs})

    except Exception as e:
        logger.error(f"Error getting training logs: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/training/progress/{job_id}",
    tags=["Training"],
    summary="Get training progress",
    description="Get progress information for a specific training job by job ID",
)
async def get_training_progress(job_id: str):
    """Get progress for a specific training job."""
    try:
        training_mgr = get_training_manager()
        status = training_mgr.get_training_status()

        if status and status["job_id"] == job_id:
            return JSONResponse({"success": True, "progress": status["progress"]})
        else:
            return JSONResponse({"success": False, "message": "Training job not found"}, status_code=404)

    except Exception as e:
        logger.error(f"Error getting training progress: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


# --- Training data ZIP upload ---


@router.post(
    UPLOAD_PATH,
    tags=["Training Data"],
    summary="Upload training data ZIP",
    description=(
        "Upload a ZIP file containing training images. Supports two formats: "
        "subdirectory-based (class dirs with images inside) and prefix-based "
        "(flat files with class prefix in filename, e.g. 3_img.jpg). "
        "Images are sorted into ground_truth/{class}/ directories. Files that are not JPEG, PNG or BMP images are "
        "skipped. Limits: 200 MB packed, 1024 MB unpacked, 100000 files."
    ),
)
async def upload_training_data(
    file: UploadFile = File(..., description="ZIP file containing training images"),
    type: str = Form(..., description="Data type: 'digits' or 'arrows'"),
):
    """Upload and sort a ZIP of training images into ground_truth directories."""
    # Validate type parameter
    if type not in ("digits", "arrows"):
        raise HTTPException(status_code=400, detail="type must be 'digits' or 'arrows'")

    # Validate file extension
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only ZIP files are supported")

    try:
        with get_job_guard().run(ZIP_IMPORT, "Another ZIP file is being imported. Try again when it is finished"):
            result = await asyncio.to_thread(import_zip, file.file, type, Path(f"/training/{type}/ground_truth"))
    except (ImportRefused, JobRefused) as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from None
    finally:
        await file.close()

    logger.info(f"ZIP import for {type}: {result.message}")
    return {
        "message": result.message,
        "format": result.format,
        "images": result.images,
        "classes": result.classes,
        "skipped": result.skipped,
    }
