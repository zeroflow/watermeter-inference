"""The correction of a picture, the way of a point through it, and regions that move along."""

from unittest.mock import patch

import cv2
import numpy as np
import pytest

from tests.unit.drawn_meter import CENTRES, jpeg, photo, raw_points
from watermeter.health import ALIGNMENT_TEXTS
from watermeter.image_pipeline import ImagePipeline
from watermeter.picture_geometry import (
    Geometry,
    ImpossibleView,
    View,
    apply_fisheye_correction,
    carry,
    correct,
    hits,
    rotate_image_full,
)

VIEWS = [
    View(),
    View(lens=-0.15, rotation=18.7),
    View(rotation=155.7),
    View(lens=0.1),
    View(lens=-0.2, tilt_x=5, tilt_y=-6, rotation=3),
    View(tilt_y=15, rotation=-100),
]
SIZES = [(800, 600), (600, 800)]


@pytest.mark.parametrize("lens", [0, -0.16, 0.2])
@pytest.mark.parametrize("rotation", [0, 18.4])
def test_pictures_without_tilt_are_the_same_as_ever(lens, rotation):
    """As the pipeline did it before tilt existed."""
    image = photo(size=(800, 600))
    earlier = apply_fisheye_correction(image, lens) if lens else image
    earlier = rotate_image_full(earlier, rotation) if rotation else earlier
    for tilt in ({}, {"tilt_x": 0, "tilt_y": 0.0}):
        config = {"detection": {"fisheye_correction": lens, "rotation": rotation, **tilt}}
        assert np.array_equal(ImagePipeline(config)._apply_geometry(image), earlier)
    assert Geometry(View(lens, 0, 0, rotation), 800, 600).size == earlier.shape[1::-1]


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("size", SIZES)
def test_a_dot_lands_where_it_is_calculated(view, size):
    width, height = size
    geometry = Geometry(view, width, height)
    for point in [(0.5, 0.5), (0.2, 0.3), (0.85, 0.75), (0.1, 0.9)]:
        x, y = int(point[0] * width), int(point[1] * height)
        image = np.zeros((height, width, 3), np.uint8)
        cv2.circle(image, (x, y), 7, (255, 255, 255), -1)
        seen = correct(image, view)
        assert seen.shape[1::-1] == geometry.size
        weight = seen[..., 0].astype(float)
        ys, xs = np.mgrid[: seen.shape[0], : seen.shape[1]]
        centre = np.array([(weight * xs).sum(), (weight * ys).sum()]) / weight.sum()
        assert np.hypot(*(centre - geometry.forward([(x, y)])[0])) < 0.15


@pytest.mark.parametrize("view", VIEWS)
def test_there_and_back(view):
    points = np.random.default_rng(3).uniform([0, 0], [1600, 1200], (50, 2))
    geometry = Geometry(view, 1600, 1200)
    assert np.allclose(geometry.backward(geometry.forward(points)), points, atol=1e-3)
    assert geometry.forward([]).shape == (0, 2)


@pytest.mark.parametrize("view", VIEWS)
def test_no_corner_is_cut_off(view):
    corners = Geometry(view, 1600, 1200).forward([(1, 1), (1599, 1), (1599, 1199), (1, 1199)])
    size = Geometry(view, 1600, 1200).size
    assert (corners > -2).all() and (corners < np.array(size) + 2).all()


def test_tilt_makes_a_side_view_straight():
    """The distances between the dials are those of the meter seen from the front."""
    seen = {"lens": -0.2, "tilt_x": 4, "tilt_y": -6, "rotation": 30}
    centres = Geometry(View(**seen), 1600, 1200).forward(raw_points(CENTRES, **seen))
    ways, true = centres - centres[0], np.array(CENTRES) - CENTRES[0]
    factor = np.hypot(*ways[3]) / np.hypot(*true[3])
    assert np.allclose(ways / factor, true, atol=0.5)


def test_the_pipeline_and_its_reference_use_the_tilt(tmp_path):
    """Readings, calibration, labelling of the archive and the one-shot command all go through the pipeline."""
    image, view = photo(size=(800, 600)), View(-0.15, 4, -3, 10)
    detection = {"fisheye_correction": view.lens, "tilt_x": view.tilt_x, "tilt_y": view.tilt_y, "rotation": 10}
    pipeline = ImagePipeline({"detection": detection, "alignment": {"method": "features"}})
    assert np.array_equal(pipeline._apply_geometry(image), correct(image, view))
    pipeline.REFERENCE_PATH = tmp_path / "reference_raw.jpg"
    pipeline.REFERENCE_PATH.write_bytes(jpeg(image))
    before = pipeline._get_feature_aligner()
    assert pipeline._get_feature_aligner() is before
    pipeline.config = {**pipeline.config, "detection": {**detection, "tilt_x": 5}}
    assert pipeline._get_feature_aligner() is not before


@pytest.mark.parametrize(
    "view",
    [
        View(tilt_x=30, tilt_y=30),  # too large
        View(lens=-0.5, tilt_x=15),  # a corner behind the horizon: this lens value shortens the focal length to 0.07
        View(tilt_x=89),
        View(tilt_x=120),
        View(tilt_x=float("nan")),
        View(lens=float("inf"), tilt_x=1),
    ],
)
def test_impossible_tilt_is_refused_before_anything_is_calculated(view):
    image = np.zeros((1200, 1600, 3), np.uint8)
    with patch.object(cv2, "warpPerspective") as warp, patch.object(cv2, "undistort") as undistort:
        with pytest.raises(ImpossibleView, match="Use less tilt"):
            correct(image, view)
    assert not warp.called and not undistort.called


@pytest.mark.parametrize("size", [(1600, 1200), (1200, 1600), (1920, 1080), (1080, 1920), (1000, 1000)])
def test_every_suggested_tilt_has_a_limited_canvas(size):
    """All lens values, except where the lens step itself leaves a tiny picture."""
    width, height = size
    for lens in np.arange(-100, 101, 4) / 100:
        focal = Geometry(View(lens), width, height)._flat[[0, 1], [0, 1]].min() / width
        for way in np.radians(range(0, 360, 45)):
            for rotation in (0, 30, 45, 90):
                view = View(lens, 15 * np.cos(way), 15 * np.sin(way), rotation)
                try:
                    canvas = Geometry(view, width, height).size
                except ImpossibleView:
                    assert focal < 0.4, view
                else:
                    assert max(canvas) <= 2.5 * max(size) and canvas[0] * canvas[1] <= 5 * width * height


def test_unusual_values_without_tilt_work_as_ever():
    image = photo(size=(400, 300))
    for lens, rotation in ((1.8, 400), (-0.5, 0), (-2, -700)):
        seen = correct(image, View(lens=lens, rotation=rotation))
        assert np.array_equal(seen, rotate_image_full(apply_fisheye_correction(image, lens), rotation))


def test_reading_with_an_impossible_tilt_is_a_named_failure():
    """A config edited by hand: no crash, no value, and the reason says which settings."""
    config = {"detection": {"tilt_x": 30, "tilt_y": 30, "digits": {"count": 1, "rois": [box(0.5, 0.5)]}}}
    images, alignment = ImagePipeline(config).process_whole_image(jpeg(photo(size=(800, 600))))
    assert images is None and not alignment.success and alignment.error_reason == "impossible_tilt"
    assert "detection.tilt_x" in ALIGNMENT_TEXTS["impossible_tilt"][1]


def box(x, y, width=0.15, height=0.2):
    return {"x": x - width / 2, "y": y - height / 2, "width": width, "height": height}


def middle(region, geometry):
    share = np.array([region["x"] + region["width"] / 2, region["y"] + region["height"] / 2])
    return share * geometry.size


@pytest.mark.parametrize("after", VIEWS)
def test_a_carried_region_shows_the_same_place(after):
    before = Geometry(View(lens=-0.3, rotation=-4), 1600, 1200)
    target = Geometry(after, 1600, 1200)
    for region in (box(0.5, 0.5), box(0.7, 0.3), box(0.3, 0.7)):
        moved = carry(region, before, target)
        raw = before.backward([middle(region, before)]), target.backward([middle(moved, target)])
        assert np.hypot(*(raw[0] - raw[1])[0]) < 0.4
        assert all(0 <= moved[key] <= 1 and moved[key] == round(moved[key], 4) for key in moved)


@pytest.mark.parametrize(("turn", "swapped"), [(0, False), (30, False), (90, True), (180, False), (-90, True)])
def test_size_of_a_carried_region(turn, swapped):
    before, after = Geometry(View(), 1600, 1200), Geometry(View(rotation=turn), 1600, 1200)
    moved = carry(box(0.5, 0.5, 0.1, 0.2), before, after)
    size = moved["width"] * after.size[0], moved["height"] * after.size[1]
    assert size == pytest.approx((240, 160) if swapped else (160, 240), abs=0.5)


def test_a_region_that_cannot_be_carried():
    corner = {"x": 0.96, "y": 0.96, "width": 0.04, "height": 0.04}
    with pytest.raises(ValueError):
        carry(corner, Geometry(View(), 1600, 1200), Geometry(View(lens=-1), 1600, 1200))


def test_hits():
    geometry = Geometry(View(), 1000, 1000)
    boxes = [box(0.3, 0.3), box(0.7, 0.3)]
    assert hits(boxes, np.array([[710, 290], [300, 320], [500, 900]]), geometry, 0.3)
    assert not hits(boxes, np.array([[710, 290], [300, 400]]), geometry, 0.3)
    assert not hits(boxes, np.array([[300, 300]]), geometry, 0.3)
    assert not hits([], np.array([[300, 300]]), geometry, 0.3)
    near = [box(0.3, 0.3), box(0.31, 0.3)]  # two boxes at one dial
    assert not hits(near, np.array([[300, 300], [800, 800]]), geometry, 0.3)


def test_view_of_a_config():
    assert View.from_config({}) == View.from_config({"detection": None}) == View()
    detection = {"fisheye_correction": -0.2, "tilt_x": 1, "tilt_y": -2, "rotation": 90}
    assert View.from_config({"detection": detection}) == View(-0.2, 1, -2, 90)
    for value in ("left", float("inf"), float("nan"), [1]):
        with pytest.raises((TypeError, ValueError)):
            View.from_config({"detection": {"rotation": value}})
