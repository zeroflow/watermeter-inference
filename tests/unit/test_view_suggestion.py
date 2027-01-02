"""Lens, tilt and rotation from the scale marks of drawn meters, and what must not give a suggestion."""

import cv2
import numpy as np
import pytest

from tests.unit.drawn_meter import CENTRES, photo, raw_points
from watermeter import view_suggestion
from watermeter.view_suggestion import (
    NO_NEEDLES,
    NO_SCALE,
    NOT_CLEAR,
    NeedleColour,
    NoSuggestion,
    dial_centres,
    suggest,
)

RED = NeedleColour()
BLUE = (200, 60, 40)


def refusal(image, colour=RED):
    with pytest.raises(NoSuggestion) as refused:
        suggest(image, 0, colour)
    return str(refused.value)


@pytest.mark.parametrize("rotation", [-170, -135, -100, -65, -30, 5, 40, 75, 110, 145])
def test_every_rotation_is_found(rotation):
    found = suggest(photo(rotation=rotation), rotation + 20, RED)
    assert found.rotation == pytest.approx(rotation, abs=0.2)
    assert found.lens == pytest.approx(-0.15, abs=0.02)
    assert (found.tilt_x, found.tilt_y, found.dials, found.direction_sure) == (0, 0, 4, True)


@pytest.mark.parametrize(("present", "expected"), [(0, 10), (-150, -170), (95, 10), (110, -170)])
def test_the_result_nearest_to_the_present_rotation_is_taken(present, expected):
    assert suggest(photo(rotation=10), present, RED).rotation == pytest.approx(expected, abs=0.2)


@pytest.mark.parametrize("lens", [-0.6, -0.3, 0, 0.1])
def test_lens(lens):
    assert suggest(photo(lens=lens), 0, RED).lens == pytest.approx(lens, abs=0.02)


@pytest.mark.parametrize(("x", "y"), [(6, 0), (0, -6), (-4, 5), (2.5, 0)])
def test_camera_that_looks_from_the_side(x, y):
    image = photo(lens=-0.2, rotation=3, tilt_x=x, tilt_y=y)
    found = suggest(image, 0, RED)
    assert (found.tilt_x, found.tilt_y) == (pytest.approx(x, abs=1), pytest.approx(y, abs=1))
    assert found.rotation == pytest.approx(3, abs=0.2) and found.lens == pytest.approx(-0.2, abs=0.02)
    flat = suggest(image, 0, RED, with_tilt=False)
    assert (flat.tilt_x, flat.tilt_y) == (0, 0) and flat.sideways == found.sideways >= 2


@pytest.mark.parametrize("x", [0, 1.5])
def test_small_tilt_is_not_suggested(x):
    found = suggest(photo(tilt_x=x), 0, RED)
    assert (found.tilt_x, found.tilt_y) == (0, 0) and found.sideways < 2


@pytest.mark.parametrize("size", [(1280, 960), (800, 600), (640, 480), (320, 240), (1200, 1600), (480, 640)])
def test_size_of_the_image(size):
    found = suggest(photo(size=size, rotation=5), 0, RED)
    assert found.rotation == pytest.approx(5, abs=0.2) and found.lens == pytest.approx(-0.15, abs=0.02)


@pytest.mark.parametrize("border", [cv2.BORDER_CONSTANT, cv2.BORDER_REPLICATE])
def test_image_that_the_camera_has_turned(border):
    """The edges of the border are long, but they are no edges of the meter."""
    image = photo(lens=0)
    matrix = cv2.getRotationMatrix2D((800, 600), 25, 1)
    found = suggest(cv2.warpAffine(image, matrix, (1600, 1200), borderMode=border), 0, RED)
    assert found.rotation == pytest.approx(25, abs=0.3)


@pytest.mark.parametrize("dials", [2, 3])
def test_fewer_dials_are_enough(dials):
    found = suggest(photo(dials=dials, rotation=8), 0, RED)
    assert found.dials == dials and found.rotation == pytest.approx(8, abs=0.3)


@pytest.mark.parametrize(
    ("image", "reason"),
    [
        (lambda: np.full((1200, 1600, 3), 205, np.uint8), NO_NEEDLES),
        (lambda: np.zeros((1200, 1600, 3), np.uint8), NO_NEEDLES),
        (lambda: (photo() * 0.1).astype(np.uint8), NO_NEEDLES),
        (lambda: photo(dials=1), NO_NEEDLES),
        (lambda: photo(needle=BLUE), NO_NEEDLES),
        (lambda: photo(marks=4), NO_SCALE),
        (lambda: cv2.GaussianBlur(photo(), (0, 0), 14), NO_SCALE),
        (lambda: photo(marks=8), NOT_CLEAR),
        (lambda: photo(marks=12), NOT_CLEAR),
        (lambda: photo(marks=20), NOT_CLEAR),
        (lambda: photo(jitter=0.1), NOT_CLEAR),
    ],
    ids=["empty", "black", "dark", "one dial", "blue", "four marks", "blurred", "8", "12", "20", "out of place"],
)
def test_no_suggestion(image, reason):
    assert refusal(image()) == reason


def test_needle_colour_of_the_config():
    config = {"inference": {"opencv_arrows": {"hue_ranges": [[100, 130]], "saturation_min": 60}}}
    colour = NeedleColour.from_config(config)
    assert colour == NeedleColour([[100, 130]], 60) and NeedleColour.from_config({}) == RED
    assert suggest(photo(needle=BLUE, rotation=4), 0, colour).rotation == pytest.approx(4, abs=0.2)
    assert refusal(photo(), colour) == NO_NEEDLES


def test_direction_is_unsure_without_print():
    found = suggest(photo(lines=False, rotation=40), 40, RED)
    assert not found.direction_sure and found.rotation == pytest.approx(40, abs=0.2)
    # The next possible angle is one mark away
    assert suggest(photo(lines=False, rotation=40), 0, RED).rotation == pytest.approx(4, abs=0.2)


def test_red_print_beside_a_needle_is_no_second_dial(monkeypatch):
    image = photo(dials=1)
    centre = raw_points(CENTRES[:1])[0]
    needles = [(centre, 115.0), (centre + 20, 115.0)]
    monkeypatch.setattr(view_suggestion, "_needles", lambda *_: needles)
    assert refusal(image) == NO_SCALE


@pytest.mark.parametrize("size", [(1600, 1200), (640, 480)])
def test_centres_are_points_of_the_raw_image(size):
    found = dial_centres(photo(size=size, rotation=18), RED)
    true = raw_points(CENTRES, rotation=18, size=size)
    assert len(found) == 4
    assert all(np.hypot(*(found - centre).T).min() < size[0] / 100 for centre in true)
    assert dial_centres(np.zeros((120, 160, 3), np.uint8), RED).shape == (0, 2)


# ----- Dark pictures -----


def dark(image, light=0.22):
    """The needles get a brightness of 44, darker than the usual limit of 50."""
    return (image * light).astype(np.uint8)


def test_dark_picture():
    image = dark(photo(rotation=8))
    found = suggest(image, 0, RED)
    assert found.rotation == pytest.approx(8, abs=0.2) and found.lens == pytest.approx(-0.15, abs=0.02)
    assert found.dials == 4 and len(dial_centres(image, RED)) == 4
    usual = NeedleColour(value_min=50)  # set by the owner, so there is no second try
    assert refusal(image, usual) == NO_NEEDLES and len(dial_centres(image, usual)) == 0


@pytest.mark.parametrize(
    ("image", "reason"),
    [
        (lambda: dark(photo(needle=None)), NO_NEEDLES),
        (lambda: dark(photo(needle=BLUE)), NO_NEEDLES),
        (lambda: dark(photo(dials=1)), NO_NEEDLES),
        (lambda: dark(photo(marks=4)), NO_SCALE),
        (lambda: dark(photo(marks=12)), NOT_CLEAR),
        (lambda: dark(np.full((1200, 1600, 3), 205, np.uint8)), NO_NEEDLES),
    ],
    ids=["no needles", "blue", "one dial", "four marks", "12", "housing"],
)
def test_no_suggestion_for_a_dark_picture(image, reason):
    assert refusal(image()) == reason


@pytest.mark.parametrize(
    ("image", "colour", "limits"),
    [
        (photo, RED, [50]),
        (lambda: dark(photo()), RED, [50, 25]),
        (lambda: dark(photo()), NeedleColour(value_min=40), [40]),
    ],
    ids=["light", "dark", "set"],
)
def test_the_usual_limit_comes_first(monkeypatch, image, colour, limits):
    """A light picture must give exactly what it gave before the limit could adapt."""
    used = []
    needles = view_suggestion._needles
    monkeypatch.setattr(view_suggestion, "_needles", lambda i, c: used.append(c.value_min) or needles(i, c))
    found = suggest(image(), 0, colour)
    assert used == limits
    assert found == suggest(image(), 0, colour._replace(value_min=limits[-1]))
