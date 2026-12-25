"""
FastAPI Web Application for Water Meter Dashboard

This module creates the FastAPI app and includes all route modules.
Route handlers are organized in watermeter/routes/.
"""

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import auth
from .auth_middleware import AuthMiddleware
from .body_limit import BodyLimitMiddleware
from .config_utils import ConfigUnreadable
from .image_hash import purge_duplicates
from .security_headers import SecurityHeadersMiddleware
from .watermeter_service import get_service

logger = logging.getLogger(__name__)


def safe_subpath(base: Path, *parts: str) -> Path:
    """Join path parts to base and verify the result stays inside base (prevents path traversal)."""
    resolved = (base / Path(*parts)).resolve()
    if not resolved.is_relative_to(base.resolve()):
        raise ValueError(f"Path traversal detected: {'/'.join(parts)}")
    return resolved


# prevent fire-and-forget tasks from being garbage-collected
_background_tasks: set = set()


def _create_background_task(coro):
    """Create an asyncio task and prevent it from being garbage-collected."""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


async def _auth_startup() -> None:
    """Seed the admin password from the environment and announce the auth state in the log.

    Never raises (D-07): the gate covers HTTP only, so a failure here must not delay the reading loop, MQTT or the
    stats loop. If the store is unusable or a supplied seed failed, the middleware keeps the web UI locked.
    """
    try:
        # AUTH-09: seed only, never an override. The value is never logged, only the variable that supplied it.
        if await asyncio.to_thread(auth.bootstrap_from_env) is auth.SeedResult.APPLIED:
            logger.info(f"Admin password set from {auth.seed_source()}; the setup page stays closed")
        state = auth.get_store().state()
        if state is auth.AuthState.UNCONFIGURED:
            logger.warning(
                "No admin password is set: the setup page at /setup is open to anyone who can reach this port. "
                f"Set the password now, or set {auth.ADMIN_PASSWORD_ENV}."
            )
            if auth.setup_token_required():
                auth.get_setup_token()  # logs the token when it generates it (D-09)
        data_dir = auth.auth_file_path().parent
        if auth.seed_source() is None and not os.path.ismount(str(data_dir)):
            logger.warning(
                f"{data_dir} is not a mounted volume: the admin password and all sessions are lost when the "
                f"container is recreated. Mount a persistent volume (for example ./data:/data) or set "
                f"{auth.ADMIN_PASSWORD_ENV} so the password is seeded on every start."
            )
    except Exception as e:
        if auth.seed_source() is not None:
            auth.get_store().block_setup()  # unknown outcome: keep the setup page closed (no effect once configured)
        logger.error(f"Auth startup checks failed: {e}; readings and MQTT continue")


def _unreadable_text(error: ConfigUnreadable) -> str:
    return f"ERROR: {error}. Correct the file on the host, then restart the container."


def _start_service():
    """The service, or the end of the process with one message if config.yaml cannot be read."""
    try:
        return get_service()
    except ConfigUnreadable as e:
        # Not an exception: the web server would log a traceback after it, and the message is the last thing to read.
        # Nothing that needs a clean end runs yet.
        print(_unreadable_text(e), file=sys.stderr, flush=True)
        os._exit(1)


def _purge_duplicates(settings: dict) -> None:
    """Delete images that wait for a label and look like another one."""
    if not settings.get("dedup_enabled", True):
        return
    training_path = Path(settings.get("save_path", "/training"))
    for model_type in ("digits", "arrows"):
        gt_dirs = None
        if settings.get("dedup_scope", "input+ground_truth") == "input+ground_truth":
            gt_base = training_path / model_type / "ground_truth"
            if gt_base.is_dir():
                gt_dirs = [d for d in gt_base.iterdir() if d.is_dir()]
        purge_duplicates(training_path / model_type / "input", settings.get("dedup_threshold", 10), gt_dirs)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle manager for FastAPI app."""
    # Startup
    logger.info("Starting Water Meter Dashboard...")
    await _auth_startup()
    service = _start_service()

    # Initialize inference service (tolerates missing models)
    from .inference import get_inference_service

    inference_svc = get_inference_service()
    try:
        inference_svc.initialize(service.config)
    except Exception as e:
        logger.warning(f"Inference initialization failed (no models?): {e}")
        logger.info("App starting without inference -- train or import models via /training")

    # Start MQTT in all modes (needed for publishing + reset even in cyclic mode)
    service.start_mqtt()

    # Start periodic training stats publishing (independent of trigger mode)
    service.start_stats_loop()

    # Evaluate the health every minute, so a missing reading is noticed too
    service.start_health_loop()

    # Cyclic readings, if configured now or later
    service.start_cyclic_loop()

    logger.info(f"Water Meter Dashboard started (trigger_mode={service.trigger_mode})")

    try:
        _purge_duplicates(service.config.get("low_confidence", {}))
    except Exception as e:  # the readings do not need these images
        logger.warning(f"Duplicate training images could not be removed: {e}")

    # Initial reading on startup (only if models are loaded)
    if inference_svc.models_loaded:
        logger.info("Triggering initial reading...")
        _create_background_task(service.process_reading())
    else:
        logger.info("Skipping initial reading (no models loaded)")

    yield

    # Shutdown
    logger.info("Shutting down Water Meter Dashboard...")
    service = get_service()
    service.stop_health_loop()
    service.stop_stats_loop()
    service.stop_cyclic_loop()
    service.stop_mqtt()
    logger.info("Water Meter Dashboard stopped")


# Define OpenAPI tags for grouping endpoints
tags_metadata = [
    {
        "name": "Pages",
        "description": "HTML page routes for the web interface",
    },
    {
        "name": "Status & Reading",
        "description": "Meter reading status, manual triggering, and value management",
    },
    {
        "name": "Configuration",
        "description": "Configuration file management (read, edit, validate)",
    },
    {
        "name": "ROI Setup",
        "description": "Region of Interest configuration (rotation, markers, digits, analog dials)",
    },
    {
        "name": "Labeling",
        "description": "Manual labeling interface for training data",
    },
    {
        "name": "Training",
        "description": "Model training job management and queue operations",
    },
    {
        "name": "Models",
        "description": "Model management, activation, archival, and deletion",
    },
    {
        "name": "Benchmarking",
        "description": "Model benchmarking against ground truth datasets",
    },
    {
        "name": "Training Data",
        "description": "Training data statistics, deduplication, pruning, and mislabel detection",
    },
]

# Create FastAPI app
app = FastAPI(
    title="AI Water Meter API",
    description="OpenVINO-based AI water meter reading system with automated training, "
    "benchmarking, and live dashboard. Supports both analog dial and digital "
    "display recognition with active learning workflows.",
    version="1.0.0",
    lifespan=lifespan,
    openapi_tags=tags_metadata,
    # The OpenAPI schema and its viewers would list every route to anyone who could reach the port.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Limits request bodies. Added first, so it is innermost: the login gate refuses anonymous requests without reading them.
app.add_middleware(BodyLimitMiddleware)

# Default-deny login gate for every HTTP request. Installed unconditionally: there is no setting that skips it.
app.add_middleware(AuthMiddleware)

# Added last, so it is outermost: the refusals of the gate carry the security headers too.
app.add_middleware(SecurityHeadersMiddleware)

# Mount static files relative to this package
_pkg_dir = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=str(_pkg_dir / "static")), name="static")

# Include route modules (imported here to avoid circular imports at module level;
# safe_subpath and other shared objects are defined above these imports)
from .routes.auth import router as auth_router  # noqa: E402
from .routes.calibration import router as calibration_router  # noqa: E402
from .routes.config import router as config_router  # noqa: E402
from .routes.health import router as health_router  # noqa: E402
from .routes.label import router as label_router  # noqa: E402
from .routes.metrics import router as metrics_router  # noqa: E402
from .routes.models import router as models_router  # noqa: E402
from .routes.mqtt import router as mqtt_router  # noqa: E402
from .routes.pages import router as pages_router  # noqa: E402
from .routes.roi import router as roi_router  # noqa: E402
from .routes.service import router as service_router  # noqa: E402
from .routes.synthetic import router as synthetic_router  # noqa: E402
from .routes.training import router as training_router  # noqa: E402

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(pages_router)
app.include_router(service_router)
app.include_router(config_router)
app.include_router(roi_router)
app.include_router(label_router)
app.include_router(training_router)
app.include_router(models_router)
app.include_router(synthetic_router)
app.include_router(mqtt_router)
app.include_router(metrics_router)
app.include_router(calibration_router)


def main():
    """Run the application directly (e.g. python -m watermeter)."""
    import uvicorn

    from .config_utils import load_runtime_config

    # Load config for port
    try:
        _config = load_runtime_config("config.yaml")
    except ConfigUnreadable as e:
        sys.exit(_unreadable_text(e))

    host = _config["dashboard"]["host"]
    port = _config["dashboard"]["port"]

    logger.info(f"Starting server on {host}:{port}")
    uvicorn.run("watermeter.app:app", host=host, port=port)


if __name__ == "__main__":
    main()
