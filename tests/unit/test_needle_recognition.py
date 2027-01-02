"""Which pixels count as needle: the limit that adapts to dark pictures, a set one, and crops without a needle."""

import cv2
import numpy as np
import pytest

from tests.unit.synthetic_dial import CENTRE, SIZE, _polar
from watermeter.arrow_calibration import needle_mask
from watermeter.calibrated_arrows import CalibratedArrowDetector, lacks_needle
from watermeter.inference import _create_arrows_backend
from watermeter.opencv_arrows import OpenCVArrowDetector, adapted_value_min, colour_settings, detect_color_mask

RED, BLUE = (18, 18, 68), (68, 24, 18)
VALUE = 3.05  # the middle of a bin of the uncalibrated reading


def dial(needle=RED, light=1.0, face=100, seed=0, noise=1.0):
    """A dial whose needle is darker at the tip, where it crosses a printed number. Returns image, needle and tip."""
    width, height = SIZE
    image = np.full((height, width, 3), face, np.uint8)
    whole, tip = np.zeros((2, height, width), np.uint8)
    for number in range(10):
        x, y = _polar(85, number) + CENTRE
        cv2.putText(image, str(number), (int(x) - 12, int(y) + 12), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (30, 30, 30), 4)
    if needle:
        corners = [_polar(95, VALUE), _polar(28, VALUE + 3.2), _polar(28, VALUE - 3.2)]
        cv2.fillPoly(whole, [np.round(np.array(corners) + CENTRE).astype(np.int32)], 1)
        cv2.circle(tip, tuple(int(v) for v in _polar(95, VALUE) + CENTRE), 32, 1, -1)
        tip &= whole
        image[whole > 0] = needle
        image[tip > 0] = np.array(needle) * 0.62  # brightness 42
    grain = np.random.default_rng(seed).normal(0, noise, image.shape)
    return np.clip(image * light + grain, 0, 255).astype(np.uint8), whole > 0, tip > 0


@pytest.mark.parametrize("light", [1.0, 0.75])
def test_the_dark_tip_belongs_to_the_needle(light):
    image, whole, tip = dial(light=light)
    assert 25 <= adapted_value_min(image) < 35
    assert needle_mask(image)[tip].mean() > 0.95 and needle_mask(image)[~whole].mean() < 0.01
    assert needle_mask(image, value_min=50)[tip].mean() < 0.05  # what a fixed limit does
    assert OpenCVArrowDetector()._detect(image)[0] == pytest.approx(VALUE, abs=0.1)


def test_half_the_light():
    image, whole, _ = dial(light=0.5)
    assert adapted_value_min(image) == 25
    assert needle_mask(image)[whole].mean() > 0.6 and not needle_mask(image, value_min=50).any()
    assert not lacks_needle(image)


@pytest.mark.parametrize("needle", [(40, 40, 200), (20, 20, 120)])
def test_light_needle_is_recognised_as_with_the_fixed_limit(needle):
    image, _, _ = dial(needle)
    assert adapted_value_min(image) == 50
    assert np.array_equal(detect_color_mask(image), detect_color_mask(image, value_min=50))


def test_noise_hardly_changes_the_limit():
    limits = [adapted_value_min(dial(seed=seed, noise=3)[0]) for seed in range(12)]
    assert max(limits) - min(limits) <= 3 and 25 <= min(limits) and max(limits) <= 50


def test_needle_of_another_colour():
    image, _, tip = dial(BLUE)
    assert needle_mask(image, [[95, 130]])[tip].mean() > 0.95
    assert adapted_value_min(image, [[95, 130]]) < 35 and adapted_value_min(image) == 50  # no red needle


@pytest.mark.parametrize("brightness", [0, 205])
def test_picture_without_any_colour_gets_the_usual_limit(brightness):
    assert adapted_value_min(np.full((60, 60, 3), brightness, np.uint8)) == 50


@pytest.mark.parametrize("limit", [0, 30, 50, 255])
def test_a_set_limit_is_used_as_it_is(limit):
    image, _, _ = dial()
    hue, sat, val = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2HSV))
    expected = ((hue <= 15) | (hue >= 165)) & (sat >= 50) & (val >= limit)
    config = {"inference": {"arrows_mode": "opencv", "opencv_arrows": {"value_min": limit}}}
    for mode, kind in (("opencv", OpenCVArrowDetector), ("calibrated", CalibratedArrowDetector)):
        config["inference"]["arrows_mode"] = mode
        detector = _create_arrows_backend(config)
        assert isinstance(detector, kind) and detector.value_min == limit
        mask = detect_color_mask(image, detector.hue_ranges, detector.saturation_min, detector.value_min)
        assert np.array_equal(mask > 0, expected)
    assert lacks_needle(image, value_min=limit) is bool(expected.mean() < 0.02)


@pytest.mark.parametrize("light", [1.0, 0.5])
@pytest.mark.parametrize("face", [205, 100, 20])
def test_face_without_a_needle(face, light):
    assert lacks_needle(dial(None, light, face, noise=4)[0])


def test_scattered_print_is_no_needle():
    image, _, _ = dial(None)
    for x in range(10, 280, 18):
        for y in range(10, 280, 18):
            image[y : y + 4, x : x + 4] = (14, 14, 40)  # dark, as print and dirt are
    assert np.mean(detect_color_mask(image) > 0) > 0.02
    assert lacks_needle(image)
    assert not lacks_needle(image, value_min=30)  # a set limit counts all pixels, as before


@pytest.mark.parametrize("section", [{}, {"opencv_arrows": None}, {"opencv_arrows": {"saturation_min": 60}}])
def test_settings_that_are_not_set(section):
    settings = colour_settings(section)
    assert settings["value_min"] is None and settings["hue_ranges"] is None
    assert settings["saturation_min"] == (60 if section.get("opencv_arrows") else 50)
    assert _create_arrows_backend({"inference": {"arrows_mode": "opencv", **section}}).value_min is None
