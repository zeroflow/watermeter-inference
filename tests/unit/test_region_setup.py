"""POST /api/roi/setup: correction and regions in one step, and what was saved compared with what was found."""

import threading

import cv2
import numpy as np
import pytest

from tests.unit.drawn_meter import CENTRES, jpeg, photo
from tests.unit.test_view_change import DIGITS, MARKS, NEW, TRUE, Setup, regions
from watermeter import config_utils, view_change
from watermeter.arrow_calibration import DialCalibration
from watermeter.calibrated_arrows import CalibratedArrowDetector, analog_rois_from_config
from watermeter.calibration_session import CalibrationSession
from watermeter.picture_geometry import Geometry, View, correct
from watermeter.region_result import carried, compare, summary
from watermeter.region_search import Regions
from watermeter.routes import roi

VIEW = View(-0.15, 0, 0, 18)
BOXES = {
    "markers": regions([(-400, -80), (200, 100)], VIEW, 0.05),
    "digits": regions([*DIGITS, (0, -250)], VIEW, 0.06),
    "analogs": regions(CENTRES, VIEW, 0.14),
}


@pytest.fixture
def setup(test_client, mock_service, tmp_path, monkeypatch):
    monkeypatch.setattr(view_change, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(roi, "REFERENCE_PATH", tmp_path / "data" / "reference_raw.jpg")
    return Setup(test_client, mock_service, tmp_path)


def mark(setup):
    return view_change.state_mark(config_utils.load_config(setup.folder / "config.yaml"))


def save(setup, **body):
    return setup.client.post("/api/roi/setup", json={"mark": mark(setup), "view": NEW, **BOXES, **body})


def test_everything_in_one_change(setup):
    config = setup.stored()
    config["detection"]["regions_to_check"] = ["markers", "digits", "analogs"]
    setup.store(config)
    assert save(setup).json() == {"success": True, "message": "Saved.", "regions": "unchanged"}
    detection = setup.stored()["detection"]
    assert detection == {
        **NEW,
        "markers": BOXES["markers"],
        "digits": {"count": 4, "rois": BOXES["digits"]},
        "analogs": {"count": 4, "rois": BOXES["analogs"]},
    }
    assert setup.service.config["detection"] == detection
    setup.service.reload_config.assert_called_once()
    text = (setup.folder / "config.yaml").read_text()
    assert text.startswith("# my comment") and "&" not in text
    picture = correct(photo(**TRUE), VIEW)
    image = cv2.imdecode(np.frombuffer(setup.files()["marker_2.jpg"], np.uint8), cv2.IMREAD_COLOR)
    x, y = (int(BOXES["markers"][1][k] * side) for k, side in (("x", picture.shape[1]), ("y", picture.shape[0])))
    assert np.abs(picture[y : y + image.shape[0], x : x + image.shape[1]].astype(int) - image).mean() < 3
    assert {"digit_4.jpg", "analog_4.jpg"} <= set(setup.files())


def test_first_setup(setup):
    setup.store({"images": {"src": "http://cam.example/a.jpg"}})
    assert save(setup).json()["success"]
    assert setup.stored()["detection"].keys() == {*NEW, *BOXES}


@pytest.mark.parametrize("left_out", ["markers", "digits", "analogs"])
def test_a_kind_that_is_left_out_moves_along(setup, left_out):
    assert save(setup, **{left_out: None}).json()["regions"] == "moved"
    detection = setup.stored()["detection"]
    points, size = {"markers": (MARKS, 0.06), "digits": (DIGITS, 0.07), "analogs": (CENTRES, 0.15)}[left_out]
    kept = detection[left_out] if left_out == "markers" else detection[left_out]["rois"]
    for region, true in zip(kept, regions(points, VIEW, size), strict=True):
        assert region["x"] + region["width"] / 2 == pytest.approx(true["x"] + size / 2, abs=0.001)
    assert "regions_to_check" not in detection
    if left_out != "digits":
        assert detection["digits"] == {"count": 4, "rois": BOXES["digits"]}


def test_kept_regions_of_an_earlier_position_have_to_be_checked(setup):
    setup.reference(photo(lens=-0.15, rotation=-100))
    before = setup.stored()["detection"]
    answer = save(setup, view={**NEW, "rotation": -100}, digits=None).json()
    assert answer == {"success": True, "message": "Saved. Check the regions that you kept.", "regions": "check"}
    after = setup.stored()["detection"]
    assert after["regions_to_check"] == ["digits"] and after["digits"] == before["digits"]


def test_without_a_correction_only_the_regions_change(setup):
    before, files = setup.stored()["detection"], setup.files()
    assert save(setup, view=None, markers=None, analogs=None).json()["regions"] == "unchanged"
    after = setup.stored()["detection"]
    assert after == {**before, "digits": {"count": 4, "rois": BOXES["digits"]}}
    assert {name: data for name, data in setup.files().items() if name in files} == files


@pytest.mark.parametrize(
    "body",
    [
        {"digits": []},
        {"digits": BOXES["analogs"] * 2},
        {"markers": BOXES["markers"][:1]},
        {"markers": BOXES["digits"]},
        {"analogs": [{"x": 0.9, "y": 0.1, "width": 0.2, "height": 0.1}]},
        {"analogs": [{"x": 0.1, "y": 0.1, "width": 0.001, "height": 0.1}]},
        {"analogs": [{"x": -0.1, "y": 0.1, "width": 0.1, "height": 0.1}]},
        {"digits": [{"x": "left", "y": 0.1, "width": 0.1, "height": 0.1}]},
        {"view": {"rotation": 400}},
        {"view": {**NEW, "tilt_x": 30, "tilt_y": 30}},
        {"view": None, "markers": None, "digits": None, "analogs": None},
    ],
)
def test_impossible_values_change_nothing(setup, body):
    before, files = setup.stored(), setup.files()
    assert save(setup, **body).status_code == 422
    assert setup.stored() == before and setup.files() == files
    setup.service.reload_config.assert_not_called()


def test_numbers_that_are_none_are_refused(setup):
    before = setup.stored()
    body = '{"mark": "a", "digits": [{"x": NaN, "y": 0.1, "width": 0.1, "height": 0.1}]}'
    headers = {"Content-Type": "application/json"}
    assert setup.client.post("/api/roi/setup", content=body, headers=headers).status_code >= 400
    assert setup.stored() == before


@pytest.mark.parametrize("change", ["image", "digits", "rotation", "other"])
def test_changed_since_the_search(setup, change):
    old = mark(setup)
    config = setup.stored()
    if change == "image":
        setup.reference(photo(lens=-0.15, rotation=17))
    elif change == "digits":
        config["detection"]["digits"]["rois"][0]["x"] += 0.01
    elif change == "rotation":
        config["detection"]["rotation"] = 3
    else:
        config["images"]["src"] = "http://cam.example/b.jpg"
    setup.store(config)
    before, files = setup.stored(), setup.files()
    answer = save(setup, mark=old)
    if change == "other":  # has nothing to do with the regions
        assert answer.json()["success"]
        return
    assert answer.status_code == 409 and answer.json()["message"].endswith("Nothing was saved. Search again.")
    assert setup.stored() == before and setup.files() == files


@pytest.mark.parametrize("fault", ["second marker", "config"])
def test_a_fault_leaves_every_file(setup, monkeypatch, fault):
    before, files, real = (setup.folder / "config.yaml").read_bytes(), setup.files(), view_change._replace
    broken = [fault]

    def replace(path, data):
        if path.name == "marker_2.jpg" and broken[0] == "second marker":
            raise OSError(28, "No space left on device")
        return real(path, data)

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(view_change, "_replace", replace)
    if fault == "config":
        monkeypatch.setattr(config_utils, "save_config", full)
    answer = save(setup)
    assert answer.status_code == 500 and "Nothing was changed" in answer.json()["message"]
    assert (setup.folder / "config.yaml").read_bytes() == before and setup.files() == files
    setup.service.reload_config.assert_not_called()


def test_small_pictures_are_not_needed(setup, monkeypatch):
    real = view_change._replace

    def replace(path, data):
        if path.name.startswith("digit"):
            raise OSError(28, "No space left on device")
        return real(path, data)

    monkeypatch.setattr(view_change, "_replace", replace)
    assert save(setup).json()["success"]


def test_markers_need_a_reference_image(setup):
    (setup.data / "reference_raw.jpg").unlink()
    before = setup.stored()
    answer = save(setup)
    assert answer.status_code == 409 and "Reload image" in answer.json()["message"]
    assert setup.stored() == before


def test_the_running_config_changes_as_a_whole(setup):
    """Whoever reads meanwhile sees all old or all new values."""
    seen, done = [], threading.Event()

    def read():
        while not done.is_set():
            detection = setup.service.config["detection"]
            seen.append((detection["rotation"], len(detection["digits"]["rois"]), detection["markers"][0]["x"]))

    reader = threading.Thread(target=read)
    reader.start()
    save(setup)
    done.set()
    reader.join()
    assert len(set(seen)) <= 2


# ----- A collection for the calibration -----


def test_collection_goes_on_and_its_calibration_uses_the_new_boxes(setup, tmp_path):
    used = []

    def calibrate(config, folder, **_):
        used.append((analog_rois_from_config(config), len(list(folder.glob("*.jpg"))), config["detection"]["rotation"]))
        raise ValueError("enough")

    session = CalibrationSession(
        tmp_path / "collection", lambda: setup.service.config, calibrate_fn=calibrate, start_thread=False
    )
    session.start("frames", 60)
    frame = jpeg(photo(**TRUE, size=(320, 240)))
    for number in range(60):
        if number == 25:
            assert save(setup).json()["success"]
            assert session.progress == "collecting"
        session.on_frame(frame, True)
    boxes = {f"analog_{i}": box for i, box in enumerate(BOXES["analogs"], start=1)}
    assert used == [(boxes, 60, 18)]


def test_only_new_dial_boxes_make_the_calibration_outdated(setup):
    saved = analog_rois_from_config(setup.stored())
    shape = ((100, 100), (50, 50), (80, 80), 0.0, [36.0 * i for i in range(10)], list(range(10)), (50, 50), "parallax")
    dials = {rid: DialCalibration(box, *shape) for rid, box in saved.items()}
    detector = CalibratedArrowDetector(dials, saved)
    before = detector.calibrated_ids
    save(setup, view=None, analogs=None)
    detector.set_rois(analog_rois_from_config(setup.stored()))
    assert detector.calibrated_ids == before and len(before) == 4
    save(setup, view=None)
    detector.set_rois(analog_rois_from_config(setup.stored()))
    assert not detector.calibrated_ids


# ----- Saved and found -----


def found(digits=None, dials=None, markers=None):
    def pick(boxes, name):
        return BOXES[name] if boxes is None else boxes

    return Regions(pick(digits, "digits"), pick(dials, "analogs"), pick(markers, "markers"))


def result(setup, regions_, before=View(rotation=17)):
    config = setup.stored()
    old, new = Geometry(before, 1600, 1200), Geometry(VIEW, 1600, 1200)
    return compare(config, regions_, {name: carried(config, name, old, new) for name in BOXES})


def test_boxes_of_this_position_fit(setup):
    kinds = result(setup, found())
    assert [kinds[name]["keep"] for name in BOXES] == [True] * 3
    assert kinds["analogs"]["text"] == "Your dials fit the image."
    assert (kinds["digits"]["first"], kinds["digits"]["last"]) == (0, 2), "the same wheels as before"
    assert kinds["analogs"]["saved"][0]["x"] == pytest.approx(BOXES["analogs"][0]["x"], abs=0.01), "moved along"


def test_boxes_of_an_earlier_position_do_not_fit(setup):
    kinds = result(setup, found(), before=View(rotation=-90))
    assert [kinds[name]["keep"] for name in BOXES] == [False] * 3
    assert all("They were set for another one" in kinds[name]["text"] for name in BOXES)
    assert (kinds["digits"]["first"], kinds["digits"]["last"]) == (1, 3), "as many as saved, from the right"


def test_two_boxes_at_one_dial_do_not_fit(setup):
    config = setup.stored()
    config["detection"]["analogs"]["rois"][1] = config["detection"]["analogs"]["rois"][0]
    setup.store(config)
    assert not result(setup, found())["analogs"]["keep"]


def test_fewer_dials_than_saved(setup):
    for before in (View(rotation=17), View(rotation=-90)):
        dials = result(setup, found(dials=BOXES["analogs"][:3]), before=before)["analogs"]
        assert dials["keep"] and dials["text"].startswith("3 dials found, 4 are saved.")


def test_kinds_that_were_not_found_stay(setup):
    kinds = result(setup, Regions())
    assert [kinds[name]["keep"] for name in BOXES] == [True] * 3
    assert kinds["digits"]["text"] == "No digits found. Your boxes stay as they are."


def test_regions_to_check_are_not_suggested(setup):
    config = setup.stored()
    config["detection"]["regions_to_check"] = ["digits"]
    setup.store(config)
    kinds = result(setup, found())
    assert [kinds[name]["keep"] for name in ("digits", "analogs", "markers")] == [False, True, True]
    assert "have to be checked" in kinds["digits"]["text"]


@pytest.mark.parametrize(("wheels", "expected"), [(3, (0, 2)), (6, (0, 5)), (8, (2, 7))])
def test_nothing_saved(wheels, expected):
    row = [{"x": 0.1 * i, "y": 0.1, "width": 0.05, "height": 0.1} for i in range(wheels)]
    nothing = {name: [] for name in BOXES}
    kinds = compare({}, found(digits=row), nothing)
    assert (kinds["digits"]["first"], kinds["digits"]["last"]) == expected
    assert not any(kind["keep"] for kind in kinds.values())
    assert kinds["analogs"]["text"] == "Compare the names with the print on the meter."
    assert "Draw them" in compare({}, Regions(), nothing)["digits"]["text"]


def test_first_sentence():
    assert summary(found()) == "Found: 4 digits and 4 dials. Compare this with your meter."
    assert summary(found(digits=[], dials=BOXES["analogs"][:1])) == "Found: 1 dial. Compare this with your meter."


def test_boxes_edited_by_hand(setup):
    for broken in ({"x": "left"}, {"width": 0}, {}):
        config = {"detection": {"digits": {"rois": [broken]}}}
        assert carried(config, "digits", None, Geometry(VIEW, 1600, 1200)) == []
