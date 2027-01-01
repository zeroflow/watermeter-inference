"""POST /api/roi/find-regions: the whole way to a saved setup, partial results, refusals, and the previews."""

import asyncio
import threading

import httpx
import numpy as np
import pytest

from tests.unit.drawn_meter import CENTRES, photo, wheel_centres
from tests.unit.test_suggest_view_route import page as suggestion_page
from tests.unit.test_view_change import Setup, regions
from watermeter import view_change, view_suggestion
from watermeter.picture_geometry import View
from watermeter.routes import calibration, roi

CAMERA = {"lens": -0.15, "rotation": 18}
VIEW = View(-0.15, 0, 0, 18)
page = suggestion_page  # the guards of both routes are the same


@pytest.fixture
def setup(page, tmp_path, monkeypatch):
    monkeypatch.setattr(view_change, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(roi, "REFERENCE_PATH", tmp_path / "data" / "reference_raw.jpg")
    setup = Setup(page.client, page.service, tmp_path)
    setup.page = page
    setup.reference(photo(wheels=5, **CAMERA))
    setup.store({"images": {"src": "http://cam.example/a.jpg"}})
    return setup


def search(setup, rotation=0, **body):
    return setup.client.post("/api/roi/find-regions", json={"rotation": rotation, **body})


def assert_at(boxes, points, camera=CAMERA, view=VIEW):
    for box, true in zip(boxes, regions(points, view, 0.1, camera), strict=True):
        for key, side in (("x", "width"), ("y", "height")):
            assert box[key] + box[side] / 2 == pytest.approx(true[key] + 0.05, abs=0.004)


def test_from_an_empty_install_to_a_saved_setup(setup):
    before = setup.stored()
    found = search(setup).json()
    assert found["success"] and found["direction_sure"]
    assert found["message"] == "Found: 5 digits and 4 dials. Compare this with your meter."
    assert found["view"]["rotation"] == pytest.approx(18, abs=0.2)
    kinds = found["regions"]
    assert_at(kinds["digits"]["found"], wheel_centres(5))
    assert_at(kinds["analogs"]["found"], CENTRES)
    assert len(kinds["markers"]["found"]) == 2 and not any(kind["keep"] for kind in kinds.values())
    assert setup.stored() == before, "nothing is saved"
    setup.service.reload_config.assert_not_called()

    body = {"mark": found["mark"], "view": found["view"], **{name: kinds[name]["found"] for name in kinds}}
    assert setup.client.post("/api/roi/setup", json=body).json()["success"]
    again = search(setup, found["view"]["rotation"]).json()
    assert all(kind["keep"] for kind in again["regions"].values()), "what was saved fits"
    assert setup.client.post("/api/roi/setup", json=body).status_code == 409, "the earlier result is outdated"


def test_saved_order_of_the_dials_is_suggested_again(setup):
    config = setup.stored()
    backwards = regions(CENTRES[::-1], VIEW, 0.13, CAMERA)
    config["detection"] = {"rotation": 18, "fisheye_correction": -0.15, "analogs": {"count": 4, "rois": backwards}}
    config["detection"]["regions_to_check"] = ["analogs"]
    setup.store(config)
    found = search(setup, 18).json()["regions"]["analogs"]
    assert not found["keep"]
    assert_at(found["found"], CENTRES[::-1])


def test_moved_camera(setup):
    config = setup.stored()
    config["detection"] = {"rotation": -90, "digits": {"count": 3, "rois": regions(wheel_centres(3), VIEW, 0.06)}}
    setup.store(config)
    digits = search(setup).json()["regions"]["digits"]
    assert not digits["keep"] and (digits["first"], digits["last"]) == (2, 4)


def test_turned_by_hand(setup):
    found = search(setup, view={"rotation": -162, "fisheye_correction": -0.15}).json()
    assert found["view"] == {"rotation": -162, "fisheye_correction": -0.15, "tilt_x": 0, "tilt_y": 0}
    assert found["direction_sure"] is None and len(found["regions"]["analogs"]["found"]) == 4
    assert_at(found["regions"]["digits"]["found"], wheel_centres(5)[::-1], view=View(-0.15, 0, 0, -162))
    answer = search(setup, view={"tilt_x": 30, "tilt_y": 30})
    assert answer.status_code == 422 and answer.json()["message"].startswith("This tilt does not work")


# ----- Partial results -----


def test_dials_only(setup):
    setup.reference(photo(**CAMERA))  # the figures are printed on the face
    found = search(setup).json()
    assert found["message"].startswith("Found: 4 dials. Compare")
    assert found["regions"]["digits"]["text"] == (
        "No digits found. They have to stand in windows of their own. Draw them."
    )


def test_digits_only(setup):
    """A meter without dials: the correction cannot be calculated, and stays as it is."""
    setup.reference(photo(lens=0, wheels=5, dials=0))
    found = search(setup).json()
    assert found["success"] and found["view"] is None
    assert found["message"].startswith("Found: 5 digits. Compare")
    assert "The correction was not calculated. Fewer than two needles" in found["message"]
    assert "as it is corrected now" in found["message"]
    assert found["regions"]["analogs"]["text"] == "No dials found. Draw them."
    assert_at(found["regions"]["digits"]["found"], wheel_centres(5), {"lens": 0}, View())


def test_no_markers(setup, monkeypatch):
    monkeypatch.setattr("watermeter.region_search.find_markers", lambda *_: [])
    found = search(setup).json()
    assert found["success"] and found["regions"]["markers"]["text"] == "No good markers found. Draw them."


def test_unsure_direction(setup):
    setup.reference(photo(lines=False, rotation=10))
    found = search(setup).json()
    assert found["direction_sure"] is False and "The direction is unsure" in found["message"]


def test_nothing_found(setup):
    setup.reference(np.full((600, 800, 3), 120, np.uint8))
    answer = search(setup)
    assert answer.status_code == 422
    assert answer.json()["message"].startswith("No digits and no dials were found. Fewer than two needles")


# ----- Refusals -----


@pytest.mark.parametrize("busy", ["separate", "training", "calibration"])
def test_refused_while_it_makes_no_sense(setup, monkeypatch, busy):
    monkeypatch.setattr(roi, "_find_regions", lambda *_: pytest.fail("must not be searched"))
    if busy == "separate":
        setup.service.config = {"images": {"process_separate": True}}
    elif busy == "training":
        setup.page.training.busy = True
    else:
        monkeypatch.setattr(roi, "calibration_runs", calibration.calibration_runs)
        setup.service.calibration_session.progress = "running"
    answer = search(setup)
    words = {"separate": "one image per digit", "training": "training", "calibration": "being calibrated"}
    assert answer.status_code == 409 and words[busy] in answer.json()["message"]


def test_reference_missing_or_damaged(setup):
    (setup.data / "reference_raw.jpg").write_bytes(b"broken")
    answer = search(setup)
    assert answer.status_code == 422 and "damaged" in answer.json()["message"]
    (setup.data / "reference_raw.jpg").unlink()
    assert search(setup).status_code == 404


def test_fault_in_the_search(setup, monkeypatch):
    def fail(*_, **__):
        raise ValueError("odd")

    monkeypatch.setattr(roi, "find_regions", fail)
    answer = search(setup)
    assert answer.status_code == 500 and answer.json()["message"] == "No result. Error: odd"


def test_correction_edited_by_hand(setup):
    setup.store({"detection": {"rotation": "left"}, "images": {"src": "http://cam.example/a.jpg"}})
    assert search(setup).json()["success"]


@pytest.mark.parametrize("body", [{"rotation": 1000}, {"view": {"rotation": "left"}}])
def test_unusable_request(setup, body):
    assert setup.client.post("/api/roi/find-regions", json=body).status_code == 422


def test_the_app_answers_during_a_search(setup, monkeypatch):
    started, go_on = threading.Event(), threading.Event()

    def slow(*_):
        started.set()
        assert go_on.wait(10)
        raise view_suggestion.NoSuggestion("enough")

    monkeypatch.setattr(roi, "_find_regions", slow)

    async def scenario():
        transport = httpx.ASGITransport(app=setup.client.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers=setup.client.headers
        ) as client:
            client.cookies.update(dict(setup.client.cookies))
            first = asyncio.create_task(client.post("/api/roi/find-regions", json={}))
            await asyncio.to_thread(started.wait, 10)
            second = await client.post("/api/roi/find-regions", json={})
            suggestion = await client.post("/api/roi/suggest-view", json={})
            health = await client.get("/health")
            unfinished = not first.done()
            go_on.set()
            return (await first), second, suggestion, health, unfinished

    first, second, suggestion, health, unfinished = asyncio.run(scenario())
    assert unfinished and health.status_code in (200, 503)
    assert second.status_code == suggestion.status_code == 409
    assert first.status_code == 422


# ----- Previews with a correction that is not saved -----


@pytest.mark.parametrize("kind", ["digit", "analog"])
def test_preview_of_a_region(setup, monkeypatch, kind):
    class NoModel:
        def get_classifier(self, _):
            return None

    monkeypatch.setattr(roi, "get_inference_service", NoModel)
    box = regions(CENTRES[:1], VIEW, 0.1, CAMERA)[0]
    view = {"rotation": 18, "fisheye_correction": -0.15}

    def picture(**body):
        answer = setup.client.post(f"/api/roi/{kind}-preview", json={**box, **body}).json()
        assert answer["success"] and answer["no_model"]
        return answer["image_base64"]

    unsaved, saved_before = picture(view=view), picture()
    assert unsaved != saved_before
    config = setup.stored()
    setup.store({**config, "detection": view})
    assert picture() == unsaved == picture(view=view)
