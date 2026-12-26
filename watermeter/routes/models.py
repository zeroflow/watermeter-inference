"""Model management routes and training data stats."""

import asyncio
import logging
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse

from .. import architectures, config_utils, watermeter_service
from ..config_changes import change_config
from ..image_hash import compute_prune_preview, confirm_prune, purge_duplicates
from ..inference import NEEDLE_METHODS, get_inference_service
from ..job_guard import MISLABEL_SCAN, JobRefused, get_job_guard
from ..mislabel_detector import confirm_mislabeled, scan_mislabeled
from ..model_manager import get_model_manager
from ..start_models import is_start_model
from ..temporary_results import MAX_AGE, TemporaryResults
from ..training_manager import get_training_manager

logger = logging.getLogger(__name__)

router = APIRouter()


def _with_zone(model: dict) -> dict:
    """The model with ``created_at_zoned``: created_at with an offset. Without one it is in the zone of the server."""
    try:
        created = datetime.fromisoformat(str(model.get("created_at")).replace("Z", "+00:00")).astimezone()
    except (ValueError, OverflowError, OSError):
        return model
    return {**model, "created_at_zoned": created.isoformat(timespec="seconds")}


def _listed(model_mgr, model_type: str) -> list[dict]:
    """The models of a type as the list shows them. The mark is not part of the metadata, which archiving writes back."""
    return [
        {**_with_zone(model), "start_model": is_start_model(model_mgr.get_model_path(model_type, model["id"]))}
        for model in model_mgr.list_models(model_type)
    ]


def _in_use(model_type: str) -> tuple[str | None, dict]:
    """The model that reads, and for the page the method and why a configured model cannot be used."""
    inference = get_inference_service()
    reader = inference.reader(model_type)
    problem = None if reader else inference.refusals.get(model_type)
    return reader and reader.model, {"method": reader and reader.method, "problem": problem}


def _activation_result(model_type: str, model_id: str) -> dict:
    """Whether the model that was just saved in the config reads now, and if not, why."""
    active, reader = _in_use(model_type)
    if active == model_id:
        message = f"Model {model_id} activated successfully"
    elif reader["method"] in NEEDLE_METHODS:
        message = (
            f"{model_id} is selected. The dials are still read by the {NEEDLE_METHODS[reader['method']].lower()}. "
            "To use it, choose “Trained model” in the Dials step of the ROI setup."
        )
    else:
        reason = reader["problem"] or "It was not loaded, see the container log"
        message = f"{model_id} was saved, but it cannot be used. {reason[0].upper()}{reason[1:]}."
    return {"success": True, "message": message, "in_use": active == model_id}


class _NotActivated(Exception):
    """The model manager did not change the config, so nothing is reloaded."""


@router.get(
    "/api/models/architectures",
    tags=["Models"],
    summary="Search model architectures",
    description="Architectures for a training with size, time and explanation: all whose name contains the words of q, "
    "or the suggested ones without q",
)
async def list_architectures(q: str | None = None):
    """The suggested architectures, or all matches of a search."""
    if q is None:
        return JSONResponse(architectures.suggestions())
    if len(q.strip()) < 2:
        return JSONResponse([])
    matches = architectures.search(q)
    if matches is None:
        return JSONResponse({"success": False, "message": architectures.UNAVAILABLE}, status_code=503)
    return JSONResponse(matches)


@router.get(
    "/api/models",
    tags=["Models"],
    summary="List models",
    description="List all trained models, optionally filtered by type (digits or arrows)",
)
async def list_models(model_type: str = None):
    """List all models, optionally filtered by type."""
    try:
        model_mgr = get_model_manager()

        if model_type:
            models = _listed(model_mgr, model_type)
            return JSONResponse({"success": True, "models": models})
        else:
            # Get both types
            digits_models = _listed(model_mgr, "digits")
            arrows_models = _listed(model_mgr, "arrows")

            # Active is what reads. The config can name another model, see configured_models
            config = config_utils.redact(watermeter_service.get_service().config)
            kinds = ("digits", "arrows")
            in_use = {kind: _in_use(kind) for kind in kinds}

            return JSONResponse(
                {
                    "success": True,
                    "models": {"digits": digits_models, "arrows": arrows_models},
                    "active_models": {kind: in_use[kind][0] for kind in kinds},
                    "configured_models": {kind: model_mgr.get_configured_model(kind, config) for kind in kinds},
                    "readers": {kind: in_use[kind][1] for kind in kinds},
                }
            )

    except Exception as e:
        logger.error(f"Error listing models: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/models/{model_type}/{model_id}",
    tags=["Models"],
    summary="Get model details",
    description="Get detailed information about a specific model including metadata and performance metrics",
)
async def get_model_details(model_type: str, model_id: str):
    """Get detailed information about a specific model."""
    try:
        model_mgr = get_model_manager()
        model = model_mgr.get_model(model_type, model_id)

        if model:
            return JSONResponse({"success": True, "model": model})
        else:
            return JSONResponse({"success": False, "message": "Model not found"}, status_code=404)

    except Exception as e:
        logger.error(f"Error getting model details: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/models/{model_type}/{model_id}/activate",
    tags=["Models"],
    summary="Activate model",
    description="Save a model in the config and reload. arrows_mode stays; in_use says whether the model reads now",
)
async def activate_model(model_type: str, model_id: str):
    """Activate a model (set it as the active model in config and reload)."""
    try:
        model_mgr = get_model_manager()

        def _activate(path):
            if not model_mgr.activate_model(model_type, model_id, path):
                raise _NotActivated

        def _reload(config):
            result = watermeter_service.get_service().reload_config(config)
            if not result.get("models_reloaded"):  # the active model again: its files can be new
                get_inference_service().reload_models(config)

        try:
            await change_config(_activate, _reload)
        except _NotActivated:
            return JSONResponse({"success": False, "message": "Failed to activate model"}, status_code=500)

        result = _activation_result(model_type, model_id)
        logger.info(f"Model saved and reloaded: {model_type}/{model_id} (in use: {result['in_use']})")
        return JSONResponse(result)

    except Exception as e:
        logger.error(f"Error activating model: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/models/{model_type}/{model_id}/archive",
    tags=["Models"],
    summary="Archive model",
    description="Archive a model (mark as archived in metadata, hide from active list)",
)
async def archive_model(model_type: str, model_id: str):
    """Archive a model (mark as archived in metadata)."""
    try:
        model_mgr = get_model_manager()
        success = model_mgr.archive_model(model_type, model_id)

        if success:
            return JSONResponse({"success": True, "message": f"Model {model_id} archived successfully"})
        else:
            return JSONResponse({"success": False, "message": "Model not found"}, status_code=404)

    except Exception as e:
        logger.error(f"Error archiving model: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.delete(
    "/api/models/{model_type}/{model_id}",
    tags=["Models"],
    summary="Delete model",
    description="Permanently delete a model and all its associated files",
)
async def delete_model(model_type: str, model_id: str):
    """Delete a model and all its files."""
    try:
        model_mgr = get_model_manager()
        success = model_mgr.delete_model(model_type, model_id)

        if success:
            return JSONResponse({"success": True, "message": f"Model {model_id} deleted successfully"})
        else:
            return JSONResponse({"success": False, "message": "Model not found"}, status_code=404)

    except Exception as e:
        logger.error(f"Error deleting model: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/models/{model_type}/{model_id}/logs",
    tags=["Models"],
    summary="Get model training logs",
    description="Get persisted training logs for a model (successful or failed)",
)
async def get_model_logs(model_type: str, model_id: str):
    """Get persisted training logs for a model (successful or failed)."""
    try:
        model_mgr = get_model_manager()
        model_mgr._validate_model_id(model_id)
        model_dir = model_mgr._get_model_types_dir(model_type) / model_id
        log_file = model_dir / "training.log"

        if not log_file.exists():
            return JSONResponse({"success": False, "message": "No training log found for this model"}, status_code=404)

        logs = log_file.read_text().split("\n")
        return JSONResponse({"success": True, "logs": logs})

    except Exception as e:
        logger.error(f"Error getting model logs: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/models/benchmark-all",
    tags=["Benchmarking"],
    summary="Start benchmark all",
    description="Start benchmarking all local models sequentially using the backend queue",
)
async def start_benchmark_all():
    """Start benchmarking all local models sequentially."""
    try:
        training_mgr = get_training_manager()
        count = training_mgr.start_benchmark_all()
        return JSONResponse({"success": True, "message": f"Benchmarking {count} models", "count": count})
    except RuntimeError as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=409)
    except Exception as e:
        logger.error(f"Error starting benchmark-all: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/models/{model_type}/{model_id}/benchmark",
    tags=["Benchmarking"],
    summary="Start benchmark",
    description="Start a benchmark job to evaluate a specific model against ground truth data",
)
async def start_benchmark(model_type: str, model_id: str):
    """Start a benchmark job for a specific model."""
    try:
        training_mgr = get_training_manager()
        job_id = training_mgr.start_benchmark(model_type, model_id)

        return JSONResponse({"success": True, "job_id": job_id, "message": "Benchmark started successfully"})

    except RuntimeError as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=409)
    except Exception as e:
        logger.error(f"Error starting benchmark: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/training-data/stats",
    tags=["Training Data"],
    summary="Get training data statistics",
    description="Get statistics about available training data (ground truth counts, unlabeled images)",
)
async def get_training_data_stats():
    """Get statistics about available training data."""
    try:
        service = watermeter_service.get_service()
        training_path = Path(service.config.get("low_confidence", {}).get("save_path", "/training"))

        stats = {"digits": {}, "arrows": {}}

        # Count images per class for digits
        digits_gt_path = training_path / "digits" / "ground_truth"
        if digits_gt_path.exists():
            for class_dir in digits_gt_path.iterdir():
                if class_dir.is_dir():
                    count = len(list(class_dir.glob("*.jpg")))
                    stats["digits"][class_dir.name] = count

        # Count images per class for arrows
        arrows_gt_path = training_path / "arrows" / "ground_truth"
        if arrows_gt_path.exists():
            for class_dir in arrows_gt_path.iterdir():
                if class_dir.is_dir():
                    count = len(list(class_dir.glob("*.jpg")))
                    stats["arrows"][class_dir.name] = count

        # Count unlabeled images
        digits_input = training_path / "digits" / "input"
        arrows_input = training_path / "arrows" / "input"

        unlabeled = {
            "digits": len(list(digits_input.glob("*.jpg"))) if digits_input.exists() else 0,
            "arrows": len(list(arrows_input.glob("*.jpg"))) if arrows_input.exists() else 0,
        }

        return JSONResponse({"success": True, "ground_truth": stats, "unlabeled": unlabeled})

    except Exception as e:
        logger.error(f"Error getting training data stats: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/training-data/dedup",
    tags=["Training Data"],
    summary="Deduplicate training data",
    description="Purge near-duplicate images from input folders using perceptual hashing",
)
async def dedup_training_data():
    """Purge near-duplicate images from input folders."""
    try:
        service = watermeter_service.get_service()
        config = service.config.get("low_confidence", {})
        training_path = Path(config.get("save_path", "/training"))
        threshold = config.get("dedup_threshold", 10)
        scope = config.get("dedup_scope", "input+ground_truth")

        results = {}
        for model_type in ("digits", "arrows"):
            input_dir = training_path / model_type / "input"
            gt_dirs = None
            if scope == "input+ground_truth":
                gt_base = training_path / model_type / "ground_truth"
                if gt_base.is_dir():
                    gt_dirs = [d for d in gt_base.iterdir() if d.is_dir()]

            results[model_type] = purge_duplicates(input_dir, threshold, gt_dirs)

        return JSONResponse({"success": True, "results": results})

    except Exception as e:
        logger.error(f"Error deduplicating training data: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


def _no_result(kind: str) -> str:
    """Message for a confirmation whose preview or scan is gone, whatever the reason."""
    return f"There is no current {kind} result: it is kept for {MAX_AGE // 60} minutes. Run the {kind} again."


# In-memory storage for prune previews (keyed by model type)
_prune_previews = TemporaryResults()


@router.post(
    "/api/training-data/prune/preview",
    tags=["Training Data"],
    summary="Preview ground truth pruning",
    description="Scan ground truth for near-duplicate images and return a preview of what would be removed",
)
async def prune_preview(request: dict):
    """
    Scan ground truth for near-duplicate images and return a preview
    of what would be removed.

    Request body: {"type": "digits" | "arrows"}
    """
    try:
        model_type = request.get("type")
        if model_type not in ("digits", "arrows"):
            return JSONResponse({"success": False, "message": "type must be 'digits' or 'arrows'"}, status_code=400)

        service = watermeter_service.get_service()
        config = service.config.get("low_confidence", {})
        training_path = Path(config.get("save_path", "/training"))
        threshold = config.get("dedup_threshold", 10)

        gt_base = training_path / model_type / "ground_truth"
        preview = compute_prune_preview(gt_base, threshold)

        # Store preview for confirm step
        _prune_previews[model_type] = preview

        # Build response (strip internal candidate lists for the API response)
        response_classes = {}
        for class_name, info in preview["classes"].items():
            response_classes[class_name] = {
                "before": info["before"],
                "after": info["after"],
                "removable": info["removable"],
            }

        return JSONResponse(
            {
                "success": True,
                "type": model_type,
                "threshold": preview["threshold"],
                "median_class_size": preview["median_class_size"],
                "total_before": preview["total_before"],
                "total_after": preview["total_after"],
                "total_removable": preview["total_removable"],
                "classes": response_classes,
            }
        )

    except Exception as e:
        logger.error(f"Error computing prune preview: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/training-data/prune/confirm",
    tags=["Training Data"],
    summary="Confirm ground truth pruning",
    description="Delete the files identified in the most recent prune preview",
)
async def prune_confirm(request: dict):
    """
    Delete the files identified in the most recent prune preview.

    Request body: {"type": "digits" | "arrows"}
    """
    try:
        model_type = request.get("type")
        if model_type not in ("digits", "arrows"):
            return JSONResponse({"success": False, "message": "type must be 'digits' or 'arrows'"}, status_code=400)

        preview = _prune_previews.get(model_type)
        if not preview:
            return JSONResponse(
                {"success": False, "message": _no_result("preview")},
                status_code=409,
            )

        service = watermeter_service.get_service()
        config = service.config.get("low_confidence", {})
        training_path = Path(config.get("save_path", "/training"))

        gt_base = training_path / model_type / "ground_truth"
        result = confirm_prune(gt_base, preview)

        # Clear stored preview after confirm
        _prune_previews.pop(model_type, None)

        return JSONResponse(
            {
                "success": True,
                "type": model_type,
                "total_deleted": result["total_deleted"],
                "total_errors": result["total_errors"],
                "classes": result["classes"],
            }
        )

    except Exception as e:
        logger.error(f"Error confirming prune: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


# ---------------------------------------------------------------------------
# BL-03: Mislabel detection
# ---------------------------------------------------------------------------

# In-memory storage for mislabel scan results (keyed by model type)
_mislabel_scans = TemporaryResults()


@router.post(
    "/api/training-data/mislabel/scan",
    tags=["Training Data"],
    summary="Scan for mislabeled images",
    description="Scan ground truth for mislabeled images using the active model. Flags images where prediction disagrees with folder label.",
)
async def mislabel_scan(request: dict):
    """
    Scan ground truth for mislabeled images using the active model.

    Runs inference on every image in ground_truth/{class}/ and flags images
    where the model prediction disagrees with the folder label.

    Request body: {"type": "digits" | "arrows"}

    Returns:
        JSON with suspects list, total_scanned, total_suspects
    """
    try:
        model_type = request.get("type")
        if model_type not in ("digits", "arrows"):
            return JSONResponse({"success": False, "message": "type must be 'digits' or 'arrows'"}, status_code=400)

        service = watermeter_service.get_service()
        config = service.config.get("low_confidence", {})
        training_path = Path(config.get("save_path", "/training"))

        # In a worker thread: a scan of a large dataset takes minutes and must not stop the event loop
        with get_job_guard().run(MISLABEL_SCAN, "A mislabel scan is already running"):
            result = await asyncio.to_thread(scan_mislabeled, model_type, training_path)

        # Store scan result for the confirm step, which needs only the paths: the images would take a lot of memory
        _mislabel_scans[model_type] = {"suspects": [{"path": s["path"]} for s in result["suspects"]]}

        return JSONResponse(
            {
                "success": True,
                "type": model_type,
                "suspects": result["suspects"],
                "total_scanned": result["total_scanned"],
                "total_suspects": result["total_suspects"],
            }
        )

    except JobRefused as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=e.status_code, headers=e.headers)
    except RuntimeError as e:
        # No active model loaded
        return JSONResponse({"success": False, "message": str(e)}, status_code=409)
    except Exception as e:
        logger.error(f"Error scanning for mislabeled images: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/training-data/mislabel/confirm",
    tags=["Training Data"],
    summary="Confirm mislabel rework",
    description="Move selected suspect images from ground truth back to input for relabeling with label hints",
)
async def mislabel_confirm(request: dict):
    """
    Move selected suspect images from ground truth back to input for relabeling.

    The filename is augmented with a label hint so the labeling UI can pre-fill
    the suggested label: {original_stem}_label={class}.jpg

    Request body: {"type": "digits" | "arrows", "selected": [list of paths]}
    """
    try:
        model_type = request.get("type")
        if model_type not in ("digits", "arrows"):
            return JSONResponse({"success": False, "message": "type must be 'digits' or 'arrows'"}, status_code=400)

        selected = request.get("selected")
        if not isinstance(selected, list):
            return JSONResponse(
                {"success": False, "message": "'selected' must be a list of file paths"}, status_code=400
            )

        if not selected:
            return JSONResponse(
                {
                    "success": True,
                    "type": model_type,
                    "moved_count": 0,
                    "error_count": 0,
                    "errors": [],
                }
            )

        # Validate that selected paths were part of the last scan
        scan = _mislabel_scans.get(model_type)
        if scan is None:
            return JSONResponse(
                {"success": False, "message": _no_result("scan")},
                status_code=409,
            )

        scan_paths = {s["path"] for s in scan["suspects"]}
        invalid_paths = [p for p in selected if p not in scan_paths]
        if invalid_paths:
            return JSONResponse(
                {"success": False, "message": f"{len(invalid_paths)} selected path(s) were not in the scan results"},
                status_code=400,
            )

        service = watermeter_service.get_service()
        config = service.config.get("low_confidence", {})
        training_path = Path(config.get("save_path", "/training"))

        result = confirm_mislabeled(model_type, training_path, selected)

        # Clear stored scan after confirm
        _mislabel_scans.pop(model_type, None)

        return JSONResponse(
            {
                "success": True,
                "type": model_type,
                "moved_count": result["moved_count"],
                "error_count": result["error_count"],
                "errors": result["errors"],
            }
        )

    except Exception as e:
        logger.error(f"Error confirming mislabel rework: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


# ---------------------------------------------------------------------------
# Training data image browsing
# ---------------------------------------------------------------------------

_VALID_MODEL_TYPES = {"digits", "arrows"}


def _validate_path_component(component: str) -> bool:
    """Return True if component is safe (no path separators, .. or .)."""
    if ".." in component:
        return False
    if component == ".":
        return False
    if "/" in component or "\\" in component:
        return False
    return True


@router.get(
    "/api/training-data/images",
    tags=["Training Data"],
    summary="List training images for a class",
    description="List JPEG filenames in ground_truth/{type}/{class_name}/ with pagination",
)
async def list_training_images(
    type: str,
    class_name: str,
    offset: int = 0,
    limit: int = 50,
):
    """List JPEG filenames in a ground truth class directory with pagination."""
    if type not in _VALID_MODEL_TYPES:
        return JSONResponse(
            {"success": False, "message": "type must be 'digits' or 'arrows'"},
            status_code=400,
        )

    if not _validate_path_component(class_name):
        return JSONResponse(
            {"success": False, "message": "Invalid class_name"},
            status_code=400,
        )

    if offset < 0:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "offset must be >= 0"},
        )
    if limit < 1 or limit > 200:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "limit must be between 1 and 200"},
        )

    try:
        service = watermeter_service.get_service()
        training_path = Path(service.config.get("low_confidence", {}).get("save_path", "/training"))
        class_dir = training_path / type / "ground_truth" / class_name

        if not class_dir.exists():
            return JSONResponse({"success": True, "filenames": [], "total": 0})

        all_files = sorted(p.name for p in class_dir.glob("*.jpg"))
        total = len(all_files)
        page = all_files[offset : offset + limit]

        return JSONResponse({"success": True, "filenames": page, "total": total})

    except Exception as e:
        logger.error(f"Error listing training images: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.get(
    "/api/training-data/image/{model_type}/{class_name}/{filename:path}",
    tags=["Training Data"],
    summary="Serve a training image",
    description="Serve a single JPEG from ground_truth/{model_type}/{class_name}/{filename}",
)
async def serve_training_image(model_type: str, class_name: str, filename: str):
    """Serve a single training image file."""
    if model_type not in _VALID_MODEL_TYPES:
        return JSONResponse(
            {"success": False, "message": "model_type must be 'digits' or 'arrows'"},
            status_code=400,
        )

    for component in (class_name, filename):
        if not _validate_path_component(component):
            return JSONResponse(
                {"success": False, "message": "Invalid path component"},
                status_code=400,
            )

    try:
        service = watermeter_service.get_service()
        training_path = Path(service.config.get("low_confidence", {}).get("save_path", "/training"))
        base_dir = training_path / model_type / "ground_truth" / class_name
        file_path = (base_dir / filename).resolve()

        # Path traversal guard
        if not file_path.is_relative_to(base_dir.resolve()):
            return JSONResponse(
                {"success": False, "message": "Invalid path"},
                status_code=400,
            )

        if not file_path.exists():
            return JSONResponse(
                {"success": False, "message": "Image not found"},
                status_code=404,
            )

        return FileResponse(str(file_path), media_type="image/jpeg")

    except Exception as e:
        logger.error(f"Error serving training image: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


# ---------------------------------------------------------------------------
# Bulk training data operations
# ---------------------------------------------------------------------------


def bulk_move_to_input_logic(training_path: Path, model_type: str, class_name: str, filenames: list[str]) -> dict:
    """Move files from ground_truth/{model_type}/{class_name}/ to input/.

    Pure logic function (no request/response handling) for testability.
    """
    from ..app import safe_subpath  # deferred to avoid circular import

    gt_dir = training_path / model_type / "ground_truth" / class_name
    input_dir = training_path / model_type / "input"
    input_dir.mkdir(parents=True, exist_ok=True)

    moved = 0
    errors = []

    for filename in filenames:
        try:
            src = safe_subpath(gt_dir, filename)
        except ValueError:
            errors.append(f"Invalid filename (path traversal): {filename}")
            continue

        if not src.exists():
            errors.append(f"File not found: {filename}")
            continue

        dest = input_dir / src.name
        if dest.exists():
            counter = 1
            stem, suffix = src.stem, src.suffix
            while dest.exists():
                dest = input_dir / f"{stem}_{counter}{suffix}"
                counter += 1

        try:
            shutil.move(str(src), str(dest))
            moved += 1
        except Exception as e:
            errors.append(f"Failed to move {filename}: {e}")

    return {"moved_count": moved, "error_count": len(errors), "errors": errors}


def bulk_delete_logic(training_path: Path, model_type: str, class_name: str, filenames: list[str]) -> dict:
    """Delete files from ground_truth/{model_type}/{class_name}/.

    Pure logic function (no request/response handling) for testability.
    """
    from ..app import safe_subpath  # deferred to avoid circular import

    gt_dir = training_path / model_type / "ground_truth" / class_name
    deleted = 0
    errors = []

    for filename in filenames:
        try:
            target = safe_subpath(gt_dir, filename)
        except ValueError:
            errors.append(f"Invalid filename (path traversal): {filename}")
            continue

        if not target.exists():
            errors.append(f"File not found: {filename}")
            continue

        try:
            target.unlink()
            deleted += 1
        except Exception as e:
            errors.append(f"Failed to delete {filename}: {e}")

    return {"deleted_count": deleted, "error_count": len(errors), "errors": errors}


@router.post(
    "/api/training-data/bulk-move-to-input",
    tags=["Training Data"],
    summary="Bulk move images to input queue",
)
async def bulk_move_to_input(request: dict):
    """Move selected training images back to the input queue for re-labeling."""
    try:
        model_type = request.get("type")
        if model_type not in _VALID_MODEL_TYPES:
            return JSONResponse(
                {"success": False, "message": "type must be 'digits' or 'arrows'"},
                status_code=400,
            )

        class_name = request.get("class_name")
        if not class_name or not _validate_path_component(class_name):
            return JSONResponse(
                {"success": False, "message": "Invalid or missing class_name"},
                status_code=400,
            )

        filenames = request.get("filenames")
        if not isinstance(filenames, list):
            return JSONResponse(
                {"success": False, "message": "'filenames' must be a list"},
                status_code=400,
            )

        if not all(isinstance(f, str) and f for f in filenames):
            return JSONResponse(
                {"success": False, "message": "All filenames must be non-empty strings"},
                status_code=400,
            )

        service = watermeter_service.get_service()
        training_path = Path(service.config.get("low_confidence", {}).get("save_path", "/training"))

        result = bulk_move_to_input_logic(training_path, model_type, class_name, filenames)

        return JSONResponse(
            {
                "success": True,
                "type": model_type,
                "moved_count": result["moved_count"],
                "error_count": result["error_count"],
                "errors": result["errors"],
            }
        )

    except Exception as e:
        logger.error(f"Error in bulk move to input: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)


@router.post(
    "/api/training-data/bulk-delete",
    tags=["Training Data"],
    summary="Bulk delete training images",
)
async def bulk_delete(request: dict):
    """Permanently delete selected training images."""
    try:
        model_type = request.get("type")
        if model_type not in _VALID_MODEL_TYPES:
            return JSONResponse(
                {"success": False, "message": "type must be 'digits' or 'arrows'"},
                status_code=400,
            )

        class_name = request.get("class_name")
        if not class_name or not _validate_path_component(class_name):
            return JSONResponse(
                {"success": False, "message": "Invalid or missing class_name"},
                status_code=400,
            )

        filenames = request.get("filenames")
        if not isinstance(filenames, list):
            return JSONResponse(
                {"success": False, "message": "'filenames' must be a list"},
                status_code=400,
            )

        if not all(isinstance(f, str) and f for f in filenames):
            return JSONResponse(
                {"success": False, "message": "All filenames must be non-empty strings"},
                status_code=400,
            )

        service = watermeter_service.get_service()
        training_path = Path(service.config.get("low_confidence", {}).get("save_path", "/training"))

        result = bulk_delete_logic(training_path, model_type, class_name, filenames)

        return JSONResponse(
            {
                "success": True,
                "type": model_type,
                "deleted_count": result["deleted_count"],
                "error_count": result["error_count"],
                "errors": result["errors"],
            }
        )

    except Exception as e:
        logger.error(f"Error in bulk delete: {e}")
        return JSONResponse({"success": False, "message": f"Error: {str(e)}"}, status_code=500)
