"""Digits, dials and markers in drawn meters, and pictures in which nothing may be found."""

import cv2
import numpy as np
import pytest

from tests.unit.drawn_meter import CENTRES, INDICATOR, RADIUS, WHEEL, jpeg, photo, raw_points, wheel_centres
from watermeter.image_pipeline import decode_image
from watermeter.picture_geometry import Geometry, View, correct
from watermeter.region_search import DIAL_BOX, dial_order, find_regions, match
from watermeter.view_suggestion import NeedleColour

RED = NeedleColour()


class Meter:
    """A drawn meter, corrected as the camera needs it, and what was found in it."""

    def __init__(self, view=View(-0.15), size=(1600, 1200), change=lambda image: image, earlier=(), **drawing):
        self.camera = {"lens": view.lens, "rotation": view.rotation, "tilt_x": view.tilt_x, "tilt_y": view.tilt_y}
        self.size, self.geometry = size, Geometry(view, *size)
        self.image = correct(change(photo(size=size, **self.camera, **{"wheels": 5, **drawing})), view)
        self.found = find_regions(self.image, self.geometry, RED, earlier_dials=earlier)

    def centres(self, boxes):
        height, width = self.image.shape[:2]
        middle = [(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2) for b in boxes]
        return np.array(middle).reshape(-1, 2) * (width, height)

    def places(self, offsets):
        return self.geometry.forward(raw_points(offsets, size=self.size, **self.camera))

    def off(self, boxes, offsets):
        """Largest distance of a box from its place, in pixels of an image of 1600."""
        assert len(boxes) == len(offsets)
        return np.hypot(*(self.centres(boxes) - self.places(offsets)).T).max() * 1600 / max(self.size)


def drawn(image):
    return find_regions(image, Geometry(View(), image.shape[1], image.shape[0]), RED)


# ----- Digits -----


@pytest.mark.parametrize("half", [False, True])
@pytest.mark.parametrize("wheels", [3, 5, 8])
def test_every_wheel_is_found(wheels, half):
    meter = Meter(wheels=wheels, half=half)
    assert meter.off(meter.found.digits, wheel_centres(wheels)) < 4


@pytest.mark.parametrize("size", [(1024, 768), (800, 600), (640, 480), (1200, 1600)])
def test_wheels_in_other_sizes(size):
    meter = Meter(size=size, half=True)
    assert meter.off(meter.found.digits, wheel_centres(5)) < 6


def test_light_from_one_side():
    def shade(image):
        return (image * np.linspace(0.35, 1.0, image.shape[1])[None, :, None]).astype(np.uint8)

    meter = Meter(change=shade)
    assert meter.off(meter.found.digits, wheel_centres(5)) < 4


def test_the_box_is_a_little_larger_than_the_window():
    meter = Meter(View())
    box = meter.found.digits[2]
    assert box["width"] * 1600 == pytest.approx(1.15 * WHEEL[0], rel=0.08)
    assert box["height"] * 1200 == pytest.approx(1.1 * WHEEL[1], rel=0.08)


def test_two_wheels_are_no_row():
    assert Meter(wheels=2).found.digits == []


def text():
    image = np.full((1200, 1600, 3), 210, np.uint8)
    for row in range(12):
        cv2.putText(image, "0123456789 METER 42", (60, 90 + 92 * row), cv2.FONT_HERSHEY_SIMPLEX, 2.6, (40,) * 3, 8)
    return image


def tiles():
    image = np.full((1200, 1600, 3), 210, np.uint8)
    for x in range(40, 1500, 100):
        for y in range(40, 1100, 130):
            cv2.rectangle(image, (x, y), (x + 70, y + 95), (110,) * 3, -1)
            cv2.putText(image, "8", (x + 12, y + 75), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (30,) * 3, 7)
    return image


def boxes():
    image = np.full((1200, 1600, 3), 210, np.uint8)
    for x in range(400, 900, 100):
        cv2.rectangle(image, (x, 500), (x + 65, 590), (110,) * 3, -1)
    return image


@pytest.mark.parametrize("picture", [text, tiles, boxes, lambda: np.full((1200, 1600, 3), 128, np.uint8)])
def test_nothing_is_found_without_a_meter(picture):
    found = drawn(picture())
    assert (found.digits, found.dials, found.markers) == ([], [], [])


# ----- Dials -----


@pytest.mark.parametrize("dials", [2, 3, 4])
def test_dials_and_their_order(dials):
    meter = Meter(dials=dials)
    assert meter.off(meter.found.dials, CENTRES[:dials]) < 2
    assert meter.found.dials[0]["width"] * 1600 < 1.05 * DIAL_BOX * RADIUS


@pytest.mark.parametrize("view", [View(-0.2, 5, -4, 3), View(-0.15, rotation=-100), View(-0.15, rotation=180)])
def test_camera_that_is_tilted_or_turned(view):
    meter = Meter(view)
    assert meter.off(meter.found.dials, CENTRES) < 4


def test_strong_lens_distortion():
    """OpenCV stretches such a picture in one direction. Dials are ellipses there."""
    meter = Meter(View(-0.8))
    stretch = meter.geometry.evening[1, 1]
    assert stretch > 1.4
    assert meter.off(meter.found.dials, CENTRES) < 4 and meter.off(meter.found.digits, wheel_centres(5)) < 5
    width, height = meter.geometry.size
    box = meter.found.dials[0]
    assert box["width"] * width == pytest.approx(box["height"] * height * stretch, rel=0.02)


@pytest.mark.parametrize("dial", range(4))
def test_needle_that_is_partly_in_the_shade(dial):
    meter = Meter(dark_needle=dial)
    assert meter.off(meter.found.dials, CENTRES) < 2


def test_a_red_spot_without_a_scale_is_no_dial():
    def spot(image):
        cv2.circle(image, (560, 560), 45, (40, 40, 200), -1)
        return image

    assert len(Meter(change=spot).found.dials) == 4


def dark(image):
    """The needles get a brightness of 44, darker than the usual limit."""
    return (image * 0.22).astype(np.uint8)


def test_dials_in_a_dark_picture():
    meter = Meter(change=dark)
    assert meter.off(meter.found.dials, CENTRES) < 2
    usual = find_regions(meter.image, meter.geometry, NeedleColour(value_min=50))
    assert usual.dials == [] and usual.digits == meter.found.digits


def test_no_dials_in_a_dark_picture_without_needles():
    def spots(image):
        for x in (300, 560, 820):
            cv2.circle(image, (x, 300), 45, (40, 40, 200), -1)
        return dark(image)

    housing = np.full((1200, 1600, 3), 205, np.uint8)
    assert drawn(dark(housing)).dials == [] and drawn(spots(housing)).dials == []


def test_without_dials_only_digits_and_markers_are_searched():
    meter = Meter()
    found = find_regions(meter.image, meter.geometry, RED, with_dials=False)
    assert found.dials == [] and len(found.digits) == 5


def test_order_of_dials():
    centres = np.array(CENTRES, dtype=float)
    assert dial_order(centres) == [0, 1, 2, 3]
    assert dial_order(centres[[2, 0, 3, 1]]) == [1, 3, 0, 2]
    line = np.array([(300, 12), (0, 0), (600, 5)], dtype=float)
    assert dial_order(line) == [1, 0, 2]
    assert dial_order(np.empty((0, 2))) == [] and dial_order(centres[:1]) == [0]


def test_order_as_it_was_saved():
    """The saved dials are numbered the other way round, and the camera was nearer then."""
    earlier = (np.array(CENTRES, dtype=float)[::-1] * 1.4 + (70, -30)).tolist()
    meter = Meter(earlier=earlier)
    assert meter.off(meter.found.dials, CENTRES[::-1]) < 2
    assert Meter(earlier=earlier[:3]).off(meter.found.dials, CENTRES[::-1]) < 2
    assert dial_order(np.array(CENTRES, dtype=float), earlier[:3]) == [0, 1, 2, 3], "another number: not comparable"
    other = [(0, 0), (900, 0), (0, 900), (900, 900)]
    assert dial_order(np.array(CENTRES, dtype=float), other) == [0, 1, 2, 3], "another arrangement"


# ----- Markers -----


def overlaps(box, centre, radius, size):
    """Whether a box comes nearer than ``radius`` to a point."""
    low = np.array([box["x"], box["y"]]) * size
    high = low + np.array([box["width"], box["height"]]) * size
    return np.hypot(*(np.clip(centre, low, high) - centre)) < radius


def test_markers_keep_away_from_what_changes():
    def shine(image):
        cv2.circle(image, (560, 620), 30, (255, 255, 255), -1)
        return image

    meter = Meter(indicator=True, change=shine)
    size = meter.geometry.size
    assert len(meter.found.markers) == 2
    for box in meter.found.markers:
        for centre in meter.places(CENTRES):
            assert not overlaps(box, centre, 1.15 * RADIUS, size)
        for centre in meter.places(wheel_centres(5)):
            assert not overlaps(box, centre, 45, size)
        assert not overlaps(box, meter.places([INDICATOR])[0], 80, size)
        assert not overlaps(box, meter.geometry.forward([(560, 620)])[0], 30, size)
        part = meter.image[int(box["y"] * size[1]) :, int(box["x"] * size[0]) :]
        part = part[: int(box["height"] * size[1]), : int(box["width"] * size[0])]
        assert part.min() > 8, "not at the black border"
        assert np.ptp(part) > 80, "something is printed there"


def test_repeated_print_is_no_marker():
    def repeat(image):
        """The same mark all over the face, in place of its text."""
        clean = photo(wheels=5, lines=False)
        for x in range(450, 1150, 150):
            for y in range(430, 1100, 110):
                part = clean[y : y + 50, x : x + 60]
                if part.min() > 190:
                    cv2.putText(clean, "E", (x + 8, y + 42), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (45,) * 3, 5)
        cv2.putText(clean, "90817264", (440, 130), cv2.FONT_HERSHEY_SIMPLEX, 2.6, (205,) * 3, 30)
        return clean

    assert Meter(View(-0.15), change=repeat).found.markers == []


def test_an_empty_face_has_no_markers():
    image = np.full((1200, 1600, 3), 205, np.uint8)
    face = photo(wheels=5, lines=False)
    image[330:] = face[330:]  # without the number above the digits
    assert drawn(image).markers == []


# ----- Comparison with saved boxes -----


def region(x, y=0.5, width=0.1, height=0.1):
    return {"x": x, "y": y, "width": width, "height": height}


@pytest.mark.parametrize(
    ("saved", "found", "fits"),
    [
        ([region(0.1), region(0.3)], [region(0.31), region(0.12), region(0.6)], [1, 0]),
        ([region(0.1), region(0.3)], [region(0.14), region(0.3)], None),
        ([region(0.1), region(0.11)], [region(0.1), region(0.3)], None),  # two at one place
        ([region(0.1), region(0.3)], [region(0.1)], None),
        ([], [region(0.1)], None),
    ],
)
def test_whether_saved_boxes_fit(saved, found, fits):
    assert match(saved, found, 0.3) == fits


def test_every_box_can_be_saved():
    meter = Meter(View(-0.15, rotation=20))
    everything = [*meter.found.digits, *meter.found.dials, *meter.found.markers]
    assert len(everything) == 11
    for box in everything:
        assert {type(value) for value in box.values()} == {float}, "as the config and the answer need it"
        assert min(box.values()) >= 0 and box["x"] + box["width"] <= 1 and box["y"] + box["height"] <= 1
        assert min(box["width"], box["height"]) >= 0.01


def test_compressed_picture():
    meter = Meter(change=lambda image: decode_image(jpeg(image, 35)))
    assert len(meter.found.digits) == 5 and len(meter.found.dials) == 4
