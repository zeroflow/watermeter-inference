"""Config management routes."""

import asyncio
import logging
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import config_utils, watermeter_service
from ..config_changes import CONFIG_PATH, change_config, update_running_config
from ..url_guard import save_error

logger = logging.getLogger(__name__)

router = APIRouter()


class ConfigSaveSubmission(BaseModel):
    """Request model for config save."""

    content: str
    save_option: str = "saveonly"  # "saveonly" or "restart"
    version: str | None = None  # from GET /api/config; refuses the save if the file changed since


class ConfigChanged(Exception):
    """The file is not the one that the editor or the checks have seen."""


def _check_version(version: str | None) -> None:
    if version is not None and version != config_utils.config_version(CONFIG_PATH):
        raise ConfigChanged


def _unusable(config) -> list[str]:
    """What the page says about settings that the service cannot use."""
    try:
        return [entry.message for entry in config_utils.unusable_settings(config)]
    except config_utils.SecretError:
        return []  # the service cannot read the file at all, but the owner can still correct it here


def _camera(config) -> str:
    return str((config.get("images") or {}).get("src") or "")


@router.get(
    "/api/config",
    tags=["Configuration"],
    summary="Get configuration",
    description="Get the current config.yaml with comments preserved. Stored secrets are replaced by a placeholder",
)
async def get_config():
    """Get the current config as YAML string (with comments preserved)."""
    try:
        if not CONFIG_PATH.exists():
            return JSONResponse({"success": False, "message": "Config file not found"}, status_code=404)

        # Stored secrets never leave the server; ruamel keeps the comments
        config, version = await asyncio.to_thread(config_utils.load_config_and_version, CONFIG_PATH)
        content = config_utils.redact_text(config)

        refresh = config_utils.refresh_setting(config)
        answer = {"success": True, "content": content, "version": version, "refresh": refresh}
        return JSONResponse({**answer, "unusable": _unusable(config)})

    except Exception as e:
        reason = config_utils.describe_error(e)
        logger.error(f"Error reading config: {reason}")
        return JSONResponse({"success": False, "message": f"Error: {reason}"}, status_code=500)


@router.post(
    "/api/config/save",
    tags=["Configuration"],
    summary="Save configuration",
    description=(
        "Save modified config.yaml with validation and optional service restart. With the version from GET /api/config "
        "the answer is 409 if the file changed since"
    ),
)
async def save_config(submission: ConfigSaveSubmission):
    """Save config with comment preservation."""
    try:
        await asyncio.to_thread(_check_version, submission.version)
        stored = await asyncio.to_thread(config_utils.load_stored, CONFIG_PATH)

        # Validate the YAML first
        validation = config_utils.validate_config(submission.content)
        if not validation["valid"]:
            message = f"Invalid config: {validation['error']}"
            hint = config_utils.removed_broker_hint(stored) if "mqtt" in validation.get("missing", []) else None
            if hint:
                message += f". {hint}"
            return JSONResponse({"success": False, "message": message}, status_code=400)

        def _build(stored):
            # Parse again each time (ruamel.yaml preserves comments), and put stored secrets back where the
            # placeholder was left unchanged
            config = config_utils.prepare_save(config_utils.load_config_string(submission.content), stored)
            config_utils.refuse_unusable_settings(config)
            return config

        # The camera check looks up a name, so it cannot wait for the save
        camera = _camera(_build(stored))
        camera_error = await save_error(camera) if camera else None
        if camera_error:
            return JSONResponse({"success": False, "message": camera_error}, status_code=400)

        def _save(path):
            """Repeats every check under the lock: another save may have finished since."""
            _check_version(submission.version)

            def build(stored):
                config = _build(stored)
                if _camera(config) != camera:
                    raise ConfigChanged
                return config

            config_utils.rewrite_config(path, build, repair=True)
            return config_utils.config_version(path)

        service = watermeter_service.get_service()
        version, reload_result = await change_config(_save, service.reload_config)
        logger.info(f"Config saved (option: {submission.save_option})")

        message = "Config saved and applied"
        if reload_result.get("mqtt_reconnected"):
            message += " (MQTT reconnected)"

        refresh = config_utils.refresh_setting(service.config)
        answer = {"success": True, "message": message, "version": version, "refresh": refresh}
        return JSONResponse({**answer, "unusable": []})  # otherwise it would not have been saved

    except config_utils.SecretError as e:
        return JSONResponse({"success": False, "message": str(e)}, status_code=400)
    except config_utils.UnusableSettings as e:
        return JSONResponse({"success": False, "unusable": True, "message": str(e)}, status_code=400)
    except ConfigChanged:
        message = (
            "The configuration was changed somewhere else, so your text was not saved. It is still in the editor: "
            "copy what you need, then press Reload to get the current configuration."
        )
        return JSONResponse({"success": False, "conflict": True, "message": message}, status_code=409)
    except Exception as e:
        reason = config_utils.describe_error(e)
        logger.error(f"Error saving config: {reason}")
        return JSONResponse({"success": False, "message": f"Error: {reason}"}, status_code=500)


@router.get(
    "/api/config/schema.json",
    tags=["Configuration"],
    summary="Get configuration schema",
    description="Get JSON schema for config validation (used by Monaco editor for autocomplete)",
)
async def get_config_schema():
    """Get JSON schema for config validation (used by Monaco editor)."""
    return JSONResponse(config_utils.get_config_schema())


ARROWS_MODES = ("model", "opencv", "calibrated")


class ArrowsModeSubmission(BaseModel):
    """Request model for switching the arrow reading backend."""

    mode: str


@router.post(
    "/api/config/arrows-mode",
    tags=["Configuration"],
    summary="Switch arrow reading mode",
    description="Set inference.arrows_mode ('model', 'opencv' or 'calibrated'), keep comments, apply immediately",
)
async def set_arrows_mode(submission: ArrowsModeSubmission):
    """Switch inference.arrows_mode and hot-reload (the arrow backend is rebuilt by reload_config)."""
    if submission.mode not in ARROWS_MODES:
        return JSONResponse(
            {"success": False, "message": f"mode must be one of {', '.join(ARROWS_MODES)}"}, status_code=400
        )
    try:

        def _update(config):
            config.setdefault("inference", {})["arrows_mode"] = submission.mode

        await update_running_config(_update)
        logger.info(f"Arrow reading mode set to {submission.mode}")
        return JSONResponse({"success": True, "mode": submission.mode})
    except Exception as e:
        logger.error(f"Error switching arrows mode: {e}")
        return JSONResponse({"success": False, "message": f"Error: {e}"}, status_code=500)


class RefreshIntervalSubmission(BaseModel):
    """Request model for the refresh interval of Home."""

    seconds: Any


@router.post(
    "/api/config/refresh-interval",
    tags=["Configuration"],
    summary="Set the refresh interval of Home",
    description="Set dashboard.auto_refresh_interval (whole seconds, 2 to 60), keep comments. Applies to Home when it "
    "is opened or reloaded",
)
async def set_refresh_interval(submission: RefreshIntervalSubmission):
    """Save dashboard.auto_refresh_interval and apply the config."""
    seconds = submission.seconds
    if not config_utils.is_refresh_interval(seconds):
        message = f"seconds must be a whole number from {config_utils.MIN_REFRESH_S} to {config_utils.MAX_REFRESH_S}"
        return JSONResponse({"success": False, "message": message}, status_code=400)
    try:

        def _update(config):
            if not config.get("dashboard"):  # missing or empty
                config["dashboard"] = {}
            config["dashboard"]["auto_refresh_interval"] = seconds

        await update_running_config(_update)
        logger.info(f"Refresh interval of Home set to {seconds} s")
        return JSONResponse({"success": True, "seconds": seconds})
    except Exception as e:
        logger.error(f"Error setting the refresh interval: {e}")
        return JSONResponse({"success": False, "message": f"Error: {e}"}, status_code=500)
