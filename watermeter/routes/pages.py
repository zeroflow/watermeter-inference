"""HTML page routes and template-based fragments."""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .. import config_utils, watermeter_service
from ..build_info import build_id
from ..health import format_age
from ..inference import get_inference_service
from ..start_models import active_start_models

router = APIRouter()

_pkg_dir = Path(__file__).resolve().parent.parent


def current_arrows_mode() -> str:
    """inference.arrows_mode of the running service ("model" when unknown); used by the nav."""
    try:
        return watermeter_service.get_service().config.get("inference", {}).get("arrows_mode", "model") or "model"
    except Exception:
        return "model"


def register_template_globals(tmpl: Jinja2Templates) -> None:
    tmpl.env.globals["arrows_mode"] = current_arrows_mode
    tmpl.env.globals["build_id"] = build_id
    tmpl.env.filters["age"] = format_age


templates = Jinja2Templates(directory=str(_pkg_dir / "templates"))
register_template_globals(templates)


@router.get(
    "/",
    response_class=HTMLResponse,
    tags=["Pages"],
    summary="Dashboard page",
    description="Render the main dashboard page showing current meter reading and status",
)
async def dashboard(request: Request):
    """Render the main dashboard page."""
    # First-run detection: no reference image -> redirect to setup wizard
    if not Path("/data/reference_raw.jpg").exists():
        return RedirectResponse("/roi-config?setup=1", status_code=303)

    service = watermeter_service.get_service()
    inference_svc = get_inference_service()
    view = service.reading_view()
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        context={
            "nav_active": "dashboard",
            "models_loaded": inference_svc.models_loaded,
            "name": view.name,
            "other_action": bool(view.status.button and view.status.button.main),
            "refresh_seconds": config_utils.refresh_interval(service.config),
        },
    )


@router.get(
    "/label",
    response_class=HTMLResponse,
    tags=["Pages"],
    summary="Labeling interface",
    description="Render the labeling interface page for manually labeling training images",
)
async def label_page(request: Request):
    """Render the labeling interface page."""
    images = watermeter_service.get_service().training_images
    context = {"nav_active": "label", "not_saved": images.error if images else None}
    context["paused"] = images.paused if images else None
    return templates.TemplateResponse(request, "label.html", context=context)


@router.get(
    "/roi-config",
    response_class=HTMLResponse,
    tags=["Pages"],
    summary="ROI configuration page",
    description="Render the ROI configuration page for setting up detection regions",
)
async def roi_config_page(request: Request):
    """Render the ROI configuration page."""
    service = watermeter_service.get_service()
    setup_mode = request.query_params.get("setup") == "1"
    image_src = config_utils.redact_url(service.config.get("images", {}).get("src", ""))
    return templates.TemplateResponse(
        request,
        "roi_config.html",
        context={
            "nav_active": "roi",
            "setup_mode": setup_mode,
            "image_src": image_src,
            "start_models": active_start_models(service.config),
            "camera_secret_stored": config_utils.SECRET_PLACEHOLDER in image_src,
        },
    )


@router.get(
    "/config-editor",
    response_class=HTMLResponse,
    tags=["Pages"],
    summary="Configuration editor",
    description="Render the config editor page with Monaco editor for YAML editing",
)
async def config_editor_page(request: Request):
    """Render the config editor page with Monaco editor."""
    refresh = config_utils.refresh_setting(watermeter_service.get_service().config)
    return templates.TemplateResponse(
        request,
        "config_editor.html",
        context={
            "nav_active": "config",
            "refresh_seconds": refresh["seconds"],
            "refresh_usable": refresh["usable"],
        },
    )


@router.get(
    "/training",
    response_class=HTMLResponse,
    tags=["Pages"],
    summary="Training management page",
    description="Render the training management page for model training and benchmarking",
)
async def training_page(request: Request):
    """Render the training management page."""
    return templates.TemplateResponse(request, "training.html", context={"nav_active": "training"})


@router.get(
    "/training/explore",
    response_class=HTMLResponse,
    tags=["Pages"],
    summary="Explore & Tune page",
    description="Render the Explore & Tune page for browsing training images and running data tools",
)
async def explore_page(request: Request):
    """Render the Explore & Tune page."""
    return templates.TemplateResponse(request, "explore.html", context={"nav_active": "training"})


@router.get(
    "/api/status/html",
    response_class=HTMLResponse,
    tags=["Status & Reading"],
    summary="Get status HTML fragment",
    description="Get current status as HTML fragment for HTMX dynamic updates",
)
async def get_status_html(request: Request):
    """The register and the one status of Home. The view is built with a fresh health result (reading_view.py)."""
    view = watermeter_service.get_service().reading_view()
    return templates.TemplateResponse(request, "status_fragment.html", context={"view": view})


@router.get(
    "/calibration",
    response_class=HTMLResponse,
    tags=["Pages"],
    summary="Arrow calibration page",
    description="Collect calibration frames, calibrate the arrow dials and review/correct the result",
)
async def calibration_page(request: Request):
    """Render the calibration tab (a hint only when arrows_mode is not 'calibrated')."""
    return templates.TemplateResponse(
        request,
        "calibration.html",
        context={"nav_active": "calibration", "mode_active": current_arrows_mode() == "calibrated"},
    )
