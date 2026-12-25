"""Label page: markup, and the behaviour of label.js in node (skipped when node is not installed)."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.templating import Jinja2Templates

from watermeter.routes import pages
from watermeter.routes.pages import register_template_globals

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def html():
    tmpl = Jinja2Templates(directory=str(ROOT / "watermeter" / "templates"))
    register_template_globals(tmpl)
    return tmpl.get_template("label.html").render(nav_active="label")


def test_no_inline_handlers_or_styles():
    source = (ROOT / "watermeter/templates/label.html").read_text()
    assert not re.search(r"\son\w+=|\sstyle=|<style", source)


def test_keypad_has_every_value_and_action(html):
    keys = re.findall(r'<button [^>]*data-key="(\w+)"', html)
    assert sorted(keys) == sorted([*"0123456789", "n", "backspace", "u", "s", "d"])
    for name in ("undo", "skip", "delete"):  # nothing to act on before the first image
        assert re.search(rf'<button [^>]*id="{name}"[^>]* disabled>', html), name


def test_remaining_images_are_numbers_without_bars(html):
    assert re.search(r'<dt>Digits left</dt><dd id="remaining-digits"', html)
    assert re.search(r'<dt>Dials left</dt><dd id="remaining-arrows"', html)
    assert "progress" not in html


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_behaviour(html):
    """A label always goes to the image on show; undo, skip, suggestions and failures."""
    result = subprocess.run(
        ["node", "tests/unit/js/label_check.js", "watermeter/static/label.js"],
        cwd=ROOT,
        env={**os.environ, "IDS": ",".join(re.findall(r'\bid="([^"]+)"', html))},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "label page: all checks passed" in result.stdout


def test_images_that_cannot_be_saved_are_named(test_client, mock_service, monkeypatch):
    tmpl = Jinja2Templates(directory=str(ROOT / "watermeter" / "templates"))
    register_template_globals(tmpl)
    monkeypatch.setattr(pages, "templates", tmpl)
    mock_service.training_images.error = "No space left on device"
    assert "Images are not saved: No space left on device" in test_client.get("/label").text
    mock_service.training_images.error = None
    assert "not saved" not in test_client.get("/label").text
