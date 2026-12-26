"""The Training and Explore pages: markup, scripts, and the time of a model."""

import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.templating import Jinja2Templates

from watermeter.routes import models
from watermeter.routes.pages import register_template_globals

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "watermeter" / "static"
TEMPLATES = ROOT / "watermeter" / "templates"
SCRIPTS = {"training": "training.js", "explore": "explore.js"}


def rendered(page: str) -> str:
    tmpl = Jinja2Templates(directory=str(TEMPLATES))
    register_template_globals(tmpl)
    return tmpl.get_template(f"{page}.html").render(nav_active="training")


@pytest.mark.parametrize("page", SCRIPTS)
def test_no_inline_code_or_styles(page):
    """A later content security policy can then forbid them. Text of the server must not become HTML either."""
    html = rendered(page).split("<body", 1)[1]
    assert not re.search(r"\s(?:on\w+|style)=", html)
    assert "<style" not in html and "<script>" not in html
    for script in (SCRIPTS[page], "training-common.js", "training-view.js"):
        assert not re.search(r"innerHTML|insertAdjacentHTML|cssText|\son\w+=\"", (STATIC / script).read_text()), script


@pytest.mark.parametrize("page", SCRIPTS)
def test_script_and_page_fit_together(page):
    html = rendered(page)
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    used = set(re.findall(r"byId\('([\w-]+)'\)", (STATIC / SCRIPTS[page]).read_text()))
    assert len(used) > 15
    assert used <= set(ids)
    referenced = re.findall(r'\b(?:for|aria-labelledby|aria-describedby|aria-controls)="([^"]+)"', html)
    assert set(referenced) <= set(ids)


def test_order_and_visibility_of_the_training_page():
    """Data, parameters, run. The introduction stays hidden until it is known that there are no images."""
    html = rendered("training")
    order = ["introduction", "stats-section", "add-data", "training-form", "progress-section", "models-section"]
    positions = [html.index(f'id="{name}"') for name in order]
    assert positions == sorted(positions)
    assert re.search(r'<section id="introduction"[^>]* hidden>', html)
    introduction = html[positions[0] : positions[1]]
    assert "<form" not in introduction and "<button" not in introduction
    add_data = html[positions[2] : positions[3]]
    for name in ("upload-form", "synthetic-form", "/app/models/digits/"):
        assert name in add_data
    assert re.search(r'<input type="text" inputmode="decimal" id="learning-rate"', html)
    assert "3e-4" not in html and "Klass" not in html


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize(
    "script, message", [("training_page_check", "training page"), ("architecture_list_check", "architecture list")]
)
def test_training_page_script(script, message):
    result = subprocess.run(
        ["node", f"tests/unit/js/{script}.js"], cwd=ROOT, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{message}: all checks passed" in result.stdout


@pytest.mark.parametrize("created", ["2026-02-17T11:55:00Z", "2026-02-17T12:55:00+01:00"])
def test_time_of_a_model_keeps_its_zone(created):
    zoned = datetime.fromisoformat(models._with_zone({"created_at": created})["created_at_zoned"])
    assert zoned == datetime.fromisoformat("2026-02-17T11:55:00+00:00")


def test_time_of_a_model_without_zone_is_the_one_of_the_server():
    """The training stores datetime.now() without an offset; the browser can be in another zone."""
    model = {"id": "a", "created_at": "2026-07-01T10:00:00.123456"}
    zoned = datetime.fromisoformat(models._with_zone(model)["created_at_zoned"])
    assert zoned == datetime(2026, 7, 1, 10).astimezone()
    assert models._with_zone(model)["created_at"] == model["created_at"]


@pytest.mark.parametrize("model", [{}, {"created_at": None}, {"created_at": ""}, {"created_at": "yesterday"}])
def test_model_without_a_usable_time_stays_in_the_list(model):
    assert models._with_zone(model) == model
