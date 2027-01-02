"""A calibration is read with the brightness limit it was made with, and the page names one that cuts off a needle."""

import base64
import json
from dataclasses import replace

import cv2
import numpy as np
import pytest

from tests.unit.synthetic_dial import CENTRE, SIZE, render_dial
from watermeter import arrow_calibration as ac
from watermeter import calibrated_arrows as ca
from watermeter.calibration_session import CalibrationSession
from watermeter.opencv_arrows import OpenCVArrowDetector, adapted_value_min

SHIFT = (12.0, -15.0)
BOXES = {
    "analog_1": {"x": 0.695, "y": 0.465, "width": 0.153, "height": 0.172},
    "analog_2": {"x": 0.613, "y": 0.655, "width": 0.15, "height": 0.17},
    "analog_3": {"x": 0.455, "y": 0.725, "width": 0.15, "height": 0.17},
    "analog_4": {"x": 0.255, "y": 0.64, "width": 0.15, "height": 0.17},
}
DIALS = list(BOXES)
HINT = "needle_cut_off"


def dark(value, seed=0, shade=0.45, shift=SHIFT, light=0.35):
    """A dial in little light that gets less from left to right, so that a fixed limit of 50 cuts off some needles."""
    image = render_dial(cv2, value, shift=shift, seed=seed).astype(float) * light
    image *= np.interp(np.arange(SIZE[0]), (100, 250), (1, shade))[:, None]
    return np.clip(image, 0, 255).astype(np.uint8)


def dial(value_min=None, box="analog_2", **values):
    return ac.DialCalibration(
        roi=BOXES[box], crop_size=SIZE, centre=CENTRE, ellipse_axes=(234.0, 224.64), ellipse_angle=0.0,
        tick_angles=[i * 36.0 for i in range(10)], tick_indices=list(range(10)),
        pivot=(CENTRE[0] + SHIFT[0], CENTRE[1] + SHIFT[1]), pivot_source="needle_axes", n_ticks=10,
        value_min=value_min, **values,
    )  # fmt: skip


def without_limit(path):
    """Make the file one of an earlier version."""
    doc = json.loads(path.read_text())
    for stored in doc["dials"].values():
        del stored["value_min"]
    path.write_text(json.dumps(doc))


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(ca, "CALIBRATION_DIR", tmp_path)
    return tmp_path


def config(**colour):
    return {
        "images": {"process_separate": False},
        "detection": {"analogs": {"rois": [BOXES[name] for name in DIALS]}},
        "inference": {
            "arrows_mode": "calibrated",
            "calibrated_arrows": {"calibration_file": "cal.json"},
            "opencv_arrows": colour,
        },
    }


def read(detector, image, name="analog_2"):
    return detector.predict_from_bytes(cv2.imencode(".png", image)[1].tobytes(), image_id=name)


def expected(image, limit):
    return round(ac.measure(ac.needle_mask(image, value_min=limit), dial())[0], 4)


@pytest.mark.parametrize(
    ("setting", "stored", "limit"),
    [
        ({"value_min": 30}, "no key", 30),
        ({"value_min": 50}, None, 50),
        ({"value_min": 40}, 30, 40),
        ({}, "no key", 50),
        ({}, None, None),
        ({}, 30, 30),
    ],
)
def test_which_limit_is_used(folder, setting, stored, limit):
    path = folder / "cal.json"
    ac.save_calibration(path, {"analog_2": dial(None if stored == "no key" else stored)}, {})
    if stored == "no key":
        without_limit(path)
    image = dark(2.3)
    assert len({expected(image, each) for each in (50, 40, 30)}) == 3  # the picture tells them apart
    detector = ca.CalibratedArrowDetector.from_config(config(**setting))
    assert read(detector, image)["value"] == expected(image, limit)
    loaded = ac.load_calibration(path)["analog_2"]
    shown = ca.compare_readings(image, loaded, config(**setting)["inference"])
    assert shown["corrected"]["value"] == round(expected(image, limit), 2)
    assert shown["measured"]["value"] == OpenCVArrowDetector(value_min=limit)._detect(image)[0]
    fixed = replace(loaded, value_min=99)  # a set limit wins
    drawn = ac.render_overlay(image, loaded, value_min=setting.get("value_min"))
    assert np.array_equal(drawn, ac.render_overlay(image, fixed, value_min=expected_limit(image, limit)))


def expected_limit(image, limit):
    return adapted_value_min(image) if limit is None else limit


def test_dial_without_a_calibration_adapts(folder):
    ac.save_calibration(folder / "cal.json", {"analog_2": dial(50)}, {})
    detector = ca.CalibratedArrowDetector.from_config(config())
    image = dark(2.3)
    assert read(detector, image, "analog_1")["class"] == str(OpenCVArrowDetector()._detect(image)[0])


def test_needle_is_missing_by_the_limit_of_the_dial(folder):
    """A reading and the note about a missing needle must not contradict each other."""
    image = dark(7.2, light=0.2)
    for stored, missing in ((50, True), (None, False)):
        ac.save_calibration(folder / "cal.json", {"analog_2": dial(stored)}, {})
        detector = ca.CalibratedArrowDetector.from_config(config())
        assert (read(detector, image)["class"] == "NaN") is missing
        assert (detector.no_needle_ids == {"analog_2"}) is missing


@pytest.mark.parametrize("limit", [None, 30])
def test_the_file_keeps_the_limit(tmp_path, limit):
    path = tmp_path / "cal.json"
    ac.save_calibration(path, {"analog_2": dial(limit)}, {})
    doc = json.loads(path.read_text())
    assert doc["version"] == 1 and doc["dials"]["analog_2"]["value_min"] == limit
    assert ac.load_calibration(path)["analog_2"] == dial(limit)
    without_limit(path)
    assert ac.load_calibration(path)["analog_2"].value_min == 50


@pytest.fixture(scope="module")
def session():
    """Images of four geared dials in little light."""
    shifts = ((-18.0, 0.0), (-13.0, -15.0), (-1.0, -20.0), (13.0, -13.0))
    return {
        name: [
            dark((total * 10**k) % 10, seed=4 * i + k, shift=shifts[k])
            for i, total in enumerate(np.linspace(5.3, 5.6, 40))
        ]
        for k, name in enumerate(DIALS)
    }


def test_new_calibration_of_a_dark_picture(session):
    before, _ = ac.calibrate_dials(session, BOXES, DIALS, value_min=50)
    after, report = ac.calibrate_dials(session, BOXES, DIALS, previous=before)
    assert {d.value_min for d in before.values()} == {50} and {d.value_min for d in after.values()} == {None}
    # Each is measured with its own limit
    values = np.array(
        [[ac.measure(ac.needle_mask(session[n][i], value_min=50), before[n])[0] for n in DIALS] for i in range(40)]
    )
    own = ac.pair_contradictions(values, DIALS)
    assert {n: pair["before"] for n, pair in report["previous"]["dials"].items()} == {
        n: round(v, 4) for n, v in own.items()
    }
    assert report["previous"]["mae"] == pytest.approx(ac.cross_arrow_mae(values))
    assert report["calibrated"]["mae_after"] < 0.02 < report["previous"]["mae"]


def test_a_set_limit_applies_to_both_sides_of_the_comparison(session):
    before, _ = ac.calibrate_dials(session, BOXES, DIALS, value_min=30)
    assert {d.value_min for d in before.values()} == {30}
    stored = {name: replace(d, value_min=50) for name, d in before.items()}  # as an earlier version stored it
    _, report = ac.calibrate_dials(session, BOXES, DIALS, value_min=30, previous=stored)
    assert report["previous"]["mae"] == pytest.approx(report["calibrated"]["mae_after"])


# ----- The note on the Calibration page -----


@pytest.fixture
def page(folder, test_client, mock_service):
    mock_service.calibration_session = CalibrationSession(
        folder, get_config=lambda: mock_service.config, calibrate_fn=None, start_thread=False
    )

    def status(image, **colour):
        mock_service.config = config(**colour)
        encoded = None if image is None else base64.b64encode(cv2.imencode(".png", image)[1].tobytes()).decode()
        seen = [{"id": "analog_2", "class": "2.30", "image_base64": encoded}] if encoded else []
        mock_service.current_state = {"predictions": seen, "analog_rois": BOXES}
        answer = test_client.get("/api/calibration/status")
        assert answer.status_code == 200
        return answer.json()[HINT]

    return status


def cut(image):
    return 1 - ac.needle_mask(image, value_min=50).sum() / ac.needle_mask(image).sum()


def test_note_about_a_needle_that_is_cut_off(folder, page):
    slightly = dark(7.2)  # most of the needle is on the lighter side
    much = dark(2.3)
    assert 0 < cut(slightly) < 0.2 < cut(much)
    ac.save_calibration(folder / "cal.json", {"analog_2": dial()}, {})
    assert page(much) == []  # made by this version
    without_limit(folder / "cal.json")
    assert page(much) == ["analog_2"]
    assert page(slightly) == [] and page(render_dial(cv2, 2.3)) == [] and page(None) == []
    assert page(much, value_min=50) == []  # the owner's choice


def test_no_note_about_a_calibration_that_is_not_used(folder, page):
    ac.save_calibration(folder / "cal.json", {"analog_2": replace(dial(), roi=BOXES["analog_3"])}, {})
    without_limit(folder / "cal.json")
    assert page(dark(2.3)) == []


def test_setting_removed_after_a_calibration_by_an_earlier_version(folder, page):
    """That file does not say that it was made with 30. The dial is then read with 50, which must not stay unnoticed."""
    image, path = dark(2.3), folder / "cal.json"
    ac.save_calibration(path, {"analog_2": dial(30)}, {})
    without_limit(path)

    assert page(image, value_min=30) == []
    assert read(ca.CalibratedArrowDetector.from_config(config(value_min=30)), image)["value"] == expected(image, 30)

    assert page(image) == ["analog_2"]
    assert read(ca.CalibratedArrowDetector.from_config(config()), image)["value"] == expected(image, 50)

    ac.save_calibration(path, {"analog_2": dial()}, {})  # calibrated again
    assert page(image) == []
    assert read(ca.CalibratedArrowDetector.from_config(config()), image)["value"] == expected(image, None)
