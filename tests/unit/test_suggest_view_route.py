"""POST /api/roi/suggest-view: the answer, every refusal, and that the app goes on meanwhile."""

import asyncio
import threading
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from tests.unit.drawn_meter import jpeg, photo
from watermeter import job_guard, view_suggestion
from watermeter.routes import calibration, roi
from watermeter.view_suggestion import Suggestion

URL = "/api/roi/suggest-view"


@pytest.fixture
def page(test_client, mock_service, tmp_path, monkeypatch):
    reference = tmp_path / "reference_raw.jpg"
    monkeypatch.setattr(roi, "REFERENCE_PATH", reference)
    monkeypatch.setattr(job_guard, "_job_guard", job_guard.JobGuard())
    training = SimpleNamespace(busy=False)
    monkeypatch.setattr(roi, "get_training_manager", lambda: training)
    monkeypatch.setattr(roi, "calibration_runs", lambda service: False)
    mock_service.config = {"detection": {"rotation": 0}}
    return SimpleNamespace(
        client=test_client,
        service=mock_service,
        training=training,
        reference=reference,
        show=lambda image: reference.write_bytes(jpeg(image)),
        ask=lambda rotation=0: test_client.post(URL, json={"rotation": rotation}),
    )


@pytest.mark.parametrize(("shown", "expected"), [(0, 18), (-150, -162), (120, 18 + 180 - 360), (100, 18)])
def test_the_nearer_of_two_angles(page, shown, expected):
    page.show(photo(lens=-0.15, rotation=18))
    found = page.ask(shown).json()
    assert found["success"] and found["direction_sure"]
    assert found["rotation"] == pytest.approx(expected, abs=0.2)
    assert found["fisheye_correction"] == pytest.approx(-0.15, abs=0.02)
    assert (found["tilt_x"], found["tilt_y"]) == (0, 0)
    assert found["message"] == "Calculated from 4 dials. Check that the digits are upright and level."
    page.service.reload_config.assert_not_called()


@pytest.mark.parametrize(("tilt", "suggested"), [(0, False), (1.5, False), (2.5, True), (6, True)])
def test_tilt_is_suggested_from_two_degrees_on(page, tilt, suggested):
    page.show(photo(lens=-0.2, rotation=5, tilt_x=tilt))
    found = page.ask().json()
    assert found["tilt_x"] == pytest.approx(tilt if suggested else 0, abs=0.4)
    assert ("from the side" in found["message"]) == suggested
    if suggested:
        assert f"by about {tilt:.0f}°" in found["message"] or tilt == 2.5


def test_unsure_direction(page):
    page.show(photo(rotation=10, lines=False))
    found = page.ask().json()
    assert found["success"] and not found["direction_sure"] and "The direction is unsure" in found["message"]


def test_needle_colour_of_the_config(page):
    page.show(photo(needle=(200, 60, 20)))  # blue
    answer = page.ask()
    assert answer.status_code == 422 and answer.json()["message"] == view_suggestion.NO_NEEDLES
    page.service.config = {"inference": {"opencv_arrows": {"hue_ranges": [[95, 130]]}}}
    assert page.ask().json()["success"]


@pytest.mark.parametrize(
    ("image", "message"),
    [
        (np.full((600, 800, 3), 120, np.uint8), view_suggestion.NO_NEEDLES),
        (photo(marks=12), view_suggestion.NOT_CLEAR),
    ],
    ids=["housing", "twelve marks"],
)
def test_no_clear_result(page, image, message):
    page.show(image)
    answer = page.ask()
    assert answer.status_code == 422 and answer.json() == {"success": False, "message": message}


def test_reference_missing_or_damaged(page):
    answer = page.ask()
    assert answer.status_code == 404 and answer.json()["message"] == "There is no reference image yet."
    page.reference.write_bytes(b"broken")
    answer = page.ask()
    assert answer.status_code == 422 and "damaged" in answer.json()["message"]


@pytest.mark.parametrize("busy", ["separate", "training", "calibration"])
def test_refused_while_it_makes_no_sense(page, monkeypatch, busy):
    page.show(photo())
    monkeypatch.setattr(roi, "_suggest", lambda *_: pytest.fail("must not be calculated"))
    if busy == "separate":
        page.service.config = {"images": {"process_separate": True}}
    elif busy == "training":
        page.training.busy = True
    else:
        monkeypatch.setattr(roi, "calibration_runs", calibration.calibration_runs)
        page.service.calibration_session.progress = "running"
    answer = page.ask()
    words = {"separate": "one image per digit", "training": "training", "calibration": "being calibrated"}
    assert answer.status_code == 409 and words[busy] in answer.json()["message"]


def test_result_without_a_usable_picture_is_no_suggestion(monkeypatch):
    def refuse(*_):
        raise view_suggestion.ImpossibleView

    monkeypatch.setattr(view_suggestion, "Geometry", refuse)
    with pytest.raises(view_suggestion.NoSuggestion, match="clear result"):
        view_suggestion.suggest(photo(), 0, view_suggestion.NeedleColour())


def test_fault_in_the_calculation(page, monkeypatch):
    def fail(*_):
        raise ValueError("odd")

    page.show(photo())
    monkeypatch.setattr(roi, "suggest", fail)
    answer = page.ask()
    assert answer.status_code == 500 and answer.json()["message"] == "No suggestion. Error: odd"


@pytest.mark.parametrize("value", ["left", 1000, None])
def test_unusable_request(page, value):
    assert page.client.post(URL, json={"rotation": value}).status_code == 422


def test_second_run_is_refused_and_the_app_answers_meanwhile(page, monkeypatch):
    started, go_on = threading.Event(), threading.Event()

    def slow(*_):
        started.set()
        assert go_on.wait(10)
        return Suggestion(1, 0, 0, 0, 4, True, 0)

    monkeypatch.setattr(roi, "_suggest", slow)

    async def scenario():
        transport = httpx.ASGITransport(app=page.client.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers=page.client.headers
        ) as client:
            client.cookies.update(dict(page.client.cookies))
            first = asyncio.create_task(client.post(URL, json={"rotation": 0}))
            await asyncio.to_thread(started.wait, 10)
            second = await client.post(URL, json={"rotation": 0})
            other = await client.get("/api/roi/config")
            unfinished = not first.done()
            go_on.set()
            return (await first), second, other, unfinished

    first, second, other, unfinished = asyncio.run(scenario())
    assert unfinished and other.status_code == 200
    assert second.status_code == 409 and "being calculated" in second.json()["message"]
    assert first.json()["success"]
    assert page.ask().json()["success"], "no waiting time afterwards"
