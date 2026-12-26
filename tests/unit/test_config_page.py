"""Config page: order, refresh setting, and the value that a correction replaces."""

import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.templating import Jinja2Templates

from watermeter import config_utils, reading_view
from watermeter.health import HealthResult

TEMPLATES = Path(__file__).resolve().parents[2] / "watermeter" / "templates"


@pytest.fixture
def page(test_client, mock_service, monkeypatch):
    """Renders the real page (the shared client stubs the templates) for a configured interval."""
    import watermeter.routes.pages as pages

    templates = Jinja2Templates(directory=str(TEMPLATES))
    pages.register_template_globals(templates)
    monkeypatch.setattr(pages, "templates", templates)

    def render(**dashboard):
        mock_service.config["dashboard"] = dashboard
        return test_client.get("/config-editor").text

    return render


def _options(html):
    select = re.search(r'<select id="refresh-interval".*?</select>', html, re.S).group()
    chosen = re.findall(r'<option value="(\d+)" selected>', select)
    return [int(v) for v in re.findall(r'<option value="(\d+)"', select)], [int(v) for v in chosen]


def _unusable_note_hidden(html):
    return " hidden>" in re.search(r'<p id="refresh-unusable"[^>]*>', html).group()


def test_settings_then_file_then_correction(page):
    html = page()
    order = [html.index(f'id="{name}"') for name in ("settings-title", "file-title", "correct-title")]
    assert order == sorted(order)
    assert re.search(r'<button[^>]*id="save-btn"[^>]*disabled>', html)


def test_page_has_no_inline_code_or_styles(page):
    html = page()
    assert not re.search(r"\son\w+=|\sstyle=|<style", html)


def test_refresh_offers_the_usual_intervals(page):
    html = page(auto_refresh_interval=15)
    assert _options(html) == ([5, 15, 30, 60], [15])
    assert _unusable_note_hidden(html)


def test_another_configured_interval_is_shown_as_it_is(page):
    assert _options(page(auto_refresh_interval=7)) == ([5, 7, 15, 30, 60], [7])


def test_unusable_interval_is_named_without_its_value(page):
    html = page(auto_refresh_interval="hunter2")
    assert _options(html) == ([5, 15, 30, 60], [config_utils.DEFAULT_REFRESH_S])
    assert not _unusable_note_hidden(html)
    assert "hunter2" not in html


@pytest.mark.parametrize(
    "config, expected",
    [
        ({}, {"seconds": 5, "usable": True}),
        ({"dashboard": None}, {"seconds": 5, "usable": True}),
        ({"dashboard": {"auto_refresh_interval": 7}}, {"seconds": 7, "usable": True}),
        ({"dashboard": {"auto_refresh_interval": 0}}, {"seconds": 5, "usable": False}),
        ({"dashboard": {"auto_refresh_interval": "a"}}, {"seconds": 5, "usable": False}),
    ],
)
def test_refresh_setting(config, expected):
    assert config_utils.refresh_setting(config) == expected


@pytest.mark.parametrize(
    "value, dials, expected",
    [(12.3, 4, "12.3000"), (12.3, 1, "12.3"), (12.0, 0, "12"), (None, 4, None)],
)
def test_accepted_reading(test_client, mock_service, value, dials, expected):
    config = {"images": {"digits": ["digit_1", "digit_2"], "arrows": [f"analog_{i + 1}" for i in range(dials)]}}
    config["images"]["process_separate"] = True
    health = MagicMock(spec=HealthResult, last_good_reading=None, age_seconds=None, reason=None, problem=False)
    mock_service.reading_view.return_value = reading_view.build_view({}, value, config, health, True)
    assert test_client.get("/api/accepted-reading").json() == {
        "value": expected,
        "decimals": dials,
        "unit": "m³",
        "pending": False,
        "suggested": expected or "",
        "suggested_from": "value" if expected else "",
    }
