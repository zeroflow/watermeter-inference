"""Saving a correction: everything in one step, and regions that move along or have to be checked."""

import asyncio
from unittest.mock import patch

import cv2
import numpy as np
import pytest
import yaml

from tests.unit.drawn_meter import CENTRES, jpeg, photo, raw_points
from watermeter import config_utils, view_change
from watermeter.camera_position import get_camera_position
from watermeter.config_utils import load_runtime_config
from watermeter.image_pipeline import ImagePipeline
from watermeter.picture_geometry import Geometry, View, correct
from watermeter.routes import roi

TRUE = {"lens": -0.15, "rotation": 18}  # of the drawn meter
OLD = View(rotation=17)  # set by hand
NEW = {"rotation": 18, "fisheye_correction": -0.15}
DIGITS = [(-310 + 92 * i + 25, -250) for i in range(3)]
MARKS = [(-330, -340), (250, -190)]


def regions(points, view, size, true=TRUE):
    """Boxes around places of the meter in the picture with this correction."""
    geometry = Geometry(view, 1600, 1200)
    result = []
    for x, y in (geometry.forward(raw_points(points, **true)) / geometry.size).tolist():
        result.append({"x": round(x - size / 2, 4), "y": round(y - size / 2, 4), "width": size, "height": size})
    return result


class Setup:
    """The service and the files of an install whose reference image shows the drawn meter."""

    def __init__(self, client, service, folder):
        self.client, self.service, self.folder = client, service, folder
        self.data = folder / "data"
        self.data.mkdir(exist_ok=True)
        self.reference(photo(**TRUE))

        def reload_config(config):
            service.config = config

        service.reload_config.side_effect = reload_config
        detection = {
            "rotation": OLD.rotation,
            "markers": regions(MARKS, OLD, 0.06),
            "digits": {"count": 3, "rois": regions(DIGITS, OLD, 0.07)},
            "analogs": {"count": 4, "rois": regions(CENTRES, OLD, 0.15)},
        }
        self.store({"detection": detection, "images": {"src": "http://cam.example/a.jpg"}})
        for number in (1, 2):
            (self.data / f"marker_{number}.jpg").write_bytes(b"old %d" % number)

    def reference(self, image):
        (self.data / "reference_raw.jpg").write_bytes(jpeg(image))

    def store(self, config):
        (self.folder / "config.yaml").write_text("# my comment\n" + yaml.safe_dump(config))
        self.service.config = load_runtime_config(self.folder / "config.yaml")

    def stored(self):
        return yaml.safe_load((self.folder / "config.yaml").read_text())

    def files(self):
        return {path.name: path.read_bytes() for path in sorted(self.data.glob("*.jpg*"))}

    def save(self, **values):
        return self.client.post("/api/roi/view", json={**NEW, **values})


@pytest.fixture
def setup(test_client, mock_service, tmp_path, monkeypatch):
    monkeypatch.setattr(view_change, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(roi, "REFERENCE_PATH", tmp_path / "data" / "reference_raw.jpg")
    return Setup(test_client, mock_service, tmp_path)


def assert_moved(setup, view):
    detection = setup.stored()["detection"]
    for name, points, size in (("markers", MARKS, 0.06), ("digits", DIGITS, 0.07), ("analogs", CENTRES, 0.15)):
        found = detection[name] if name == "markers" else detection[name]["rois"]
        for region, true in zip(found, regions(points, view, size)):
            centre = [region[k] + region[s] / 2 for k, s in (("x", "width"), ("y", "height"))]
            assert centre == pytest.approx([true["x"] + size / 2, true["y"] + size / 2], abs=0.001), name
    assert "regions_to_check" not in detection
    return detection


def test_regions_of_this_picture_move_along(setup):
    answer = setup.save()
    assert answer.status_code == 200 and answer.json()["regions"] == "moved"
    detection = assert_moved(setup, View(-0.15, 0, 0, 18))
    assert (detection["rotation"], detection["fisheye_correction"]) == (18, -0.15)
    assert detection["digits"]["count"] == 3 and detection["analogs"]["count"] == 4
    assert (setup.folder / "config.yaml").read_text().startswith("# my comment")
    assert setup.service.config["detection"] == detection
    setup.service.reload_config.assert_called_once()  # a reading never sees a part of it
    setup.service.invalidate_marker_cache.assert_called_once()


def test_regions_move_along_in_a_dark_picture(setup):
    setup.reference((photo(**TRUE) * 0.22).astype(np.uint8))  # needles darker than the usual limit
    assert setup.save().json()["regions"] == "moved"
    assert_moved(setup, View(-0.15, 0, 0, 18))


def test_markers_are_cut_from_the_new_picture(setup):
    setup.save()
    picture = correct(photo(**TRUE), View(-0.15, 0, 0, 18))
    for number, region in enumerate(setup.stored()["detection"]["markers"], start=1):
        image = cv2.imdecode(np.frombuffer(setup.files()[f"marker_{number}.jpg"], np.uint8), cv2.IMREAD_COLOR)
        height, width = picture.shape[:2]
        x, y = int(region["x"] * width), int(region["y"] * height)
        part = picture[y : y + image.shape[0], x : x + image.shape[1]]
        assert image.shape[0] == int(region["height"] * height)
        assert np.abs(part.astype(int) - image).mean() < 3
    assert sorted(setup.files()) == ["marker_1.jpg", "marker_2.jpg", "reference_raw.jpg"]  # no temporary file


def test_tilt_is_saved_with_the_rest(setup):
    assert setup.save(tilt_x=3, tilt_y=-2.5).json()["regions"] == "moved"
    detection = assert_moved(setup, View(-0.15, 3, -2.5, 18))
    assert (detection["tilt_x"], detection["tilt_y"]) == (3, -2.5)
    config = setup.client.get("/api/roi/config").json()
    assert (config["tilt_x"], config["tilt_y"]) == (3, -2.5)
    assert setup.save().json()["regions"] == "moved"  # without tilt again
    assert not {"tilt_x", "tilt_y"} & set(assert_moved(setup, View(-0.15, 0, 0, 18)))


def test_earlier_routes_keep_the_tilt(setup):
    setup.save(tilt_x=3)
    setup.client.post("/api/roi/rotation", json={"rotation": 20})
    assert setup.stored()["detection"]["tilt_x"] == 3
    assert_moved(setup, View(-0.15, 3, 0, 20))


def test_half_a_turn(setup):
    assert setup.save(rotation=-162).json()["regions"] == "moved"
    assert_moved(setup, View(-0.15, 0, 0, -162))


def test_regions_of_an_earlier_camera_position_keep_their_numbers(setup):
    setup.reference(photo(lens=-0.15, rotation=-100))
    before, files = setup.stored()["detection"], setup.files()
    answer = setup.save(rotation=-100)
    assert answer.json() == {"success": True, "message": "Correction saved. Check the regions.", "regions": "check"}
    after = setup.stored()["detection"]
    assert after.pop("regions_to_check") == ["markers", "digits", "analogs"]
    assert after == {**before, "rotation": -100, "fisheye_correction": -0.15}
    assert setup.files() == files
    assert setup.client.get("/api/roi/config").json()["regions_to_check"] == ["markers", "digits", "analogs"]


@pytest.mark.parametrize("fault", ["no dial boxes", "two boxes at one dial", "no reference", "dark", "broken box"])
def test_without_confirmation_the_numbers_stay(setup, fault):
    config = setup.stored()
    if fault == "no dial boxes":
        del config["detection"]["analogs"]
    elif fault == "two boxes at one dial":
        config["detection"]["analogs"]["rois"][1] = config["detection"]["analogs"]["rois"][0]
    elif fault == "broken box":
        config["detection"]["digits"]["rois"][0]["width"] = "wide"
    elif fault == "dark":
        setup.reference(photo(**TRUE) // 10)
    else:
        (setup.data / "reference_raw.jpg").unlink()
    setup.store(config)
    files = setup.files()
    assert setup.save().json()["regions"] == "check"
    after = setup.stored()["detection"]
    assert after.pop("regions_to_check") == [n for n in ("markers", "digits", "analogs") if n in config["detection"]]
    assert after == {**config["detection"], **NEW} and setup.files() == files


def test_same_values_and_no_regions_change_nothing_else(setup):
    before, files = setup.stored()["detection"], setup.files()
    assert setup.save(rotation=17, fisheye_correction=0).json()["regions"] == "unchanged"
    assert setup.stored()["detection"] == before and setup.files() == files
    setup.store({"detection": {"markers": [], "digits": {"count": 3, "rois": []}}})
    assert setup.save().json() == {"success": True, "message": "Correction saved.", "regions": "unchanged"}
    assert setup.stored()["detection"]["rotation"] == 18 and "regions_to_check" not in setup.stored()["detection"]


@pytest.mark.parametrize(
    "values", [{"rotation": 400}, {"tilt_x": 31}, {"fisheye_correction": -1.5}, {"rotation": "left"}]
)
def test_impossible_values_are_refused(setup, values):
    before = setup.stored()
    assert setup.save(**values).status_code == 422
    assert setup.stored() == before


def test_impossible_tilt_is_refused_before_anything_is_stored(setup):
    before, files = (setup.folder / "config.yaml").read_bytes(), setup.files()
    for values in ({"tilt_x": 30, "tilt_y": 30}, {"fisheye_correction": -0.5, "tilt_x": 15}):
        answer = setup.save(**values)
        assert answer.status_code == 422 and answer.json()["message"].startswith("Not saved. This tilt does not work")
        answer = setup.client.post("/api/roi/correction-preview", json={**NEW, **values})
        assert answer.status_code == 422 and answer.json()["message"].startswith("This tilt does not work")
    assert (setup.folder / "config.yaml").read_bytes() == before and setup.files() == files
    setup.service.reload_config.assert_not_called()


def test_earlier_route_cannot_make_the_saved_tilt_impossible(setup):
    setup.save(tilt_x=15, fisheye_correction=0)
    before = setup.stored()
    answer = setup.client.post("/api/roi/fisheye", json={"fisheye_correction": -0.5})
    assert answer.status_code == 422 and answer.json().keys() == {"success", "message"}
    assert setup.stored() == before


def test_impossible_tilt_from_the_file_can_be_corrected_on_the_page(setup):
    config = setup.stored()
    config["detection"] |= {"tilt_x": 30, "tilt_y": 30}
    setup.store(config)
    assert setup.save().json()["regions"] == "check"
    assert "tilt_x" not in setup.stored()["detection"]


@pytest.mark.parametrize("values", [{"rotation": 361}, {"fisheye_correction": 1.1}, {"tilt_y": -31}])
def test_preview_has_the_limits_of_saving(setup, values):
    assert setup.client.post("/api/roi/correction-preview", json=values).status_code == 422
    assert setup.client.post("/api/roi/correction-preview", json={"rotation": 185, "fisheye_correction": 1}).json()[
        "success"
    ]


# ----- The routes of earlier versions -----


@pytest.mark.parametrize(
    ("method", "route", "body", "message", "expected"),
    [
        ("post", "rotation", {"rotation": 18}, "Rotation saved: 18.0", View(rotation=18)),
        ("delete", "rotation", None, "Rotation deleted", View()),
        ("post", "fisheye", {"fisheye_correction": -0.15}, "Fisheye correction saved: -0.15", View(-0.15, 0, 0, 17)),
        ("delete", "fisheye", None, "Fisheye correction deleted", View(rotation=17)),
    ],
)
def test_earlier_routes_answer_as_before_and_move_the_regions(setup, method, route, body, message, expected):
    answer = setup.client.request(method, f"/api/roi/{route}", json=body)
    assert answer.status_code == 200 and answer.json() == {"success": True, "message": message}
    assert_moved(setup, expected)


# ----- Saving the regions again -----


def test_each_saved_region_is_checked(setup):
    setup.reference(photo(lens=-0.15, rotation=-100))
    setup.save(rotation=-100)
    setup.client.delete("/api/roi/analogs")
    assert setup.stored()["detection"]["regions_to_check"] == ["markers", "digits"]
    rois = setup.stored()["detection"]["digits"]["rois"]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cv2, "imwrite", lambda *_: True)  # the route writes previews to /data
        assert setup.client.post("/api/roi/digits", json={"count": 3, "rois": rois}).json()["success"]
        assert setup.stored()["detection"]["regions_to_check"] == ["markers"]
        markers = setup.stored()["detection"]["markers"]
        assert setup.client.post("/api/roi/markers", json={"markers": markers}).json()["success"]
    assert "regions_to_check" not in setup.stored()["detection"]
    assert setup.client.get("/api/roi/config").json()["regions_to_check"] == []


def test_regions_that_wait_for_a_check_still_wait_after_the_next_correction(setup):
    config = setup.stored()
    config["detection"]["regions_to_check"] = ["markers"]
    setup.store(config)
    files = setup.files()
    assert setup.save().json()["regions"] == "moved"
    assert setup.stored()["detection"]["regions_to_check"] == ["markers"]
    assert setup.files() == files  # they may show anything, so no marker is made of it


# ----- Faults and changes in between -----


def test_failed_save_leaves_everything(setup, monkeypatch):
    before, files = (setup.folder / "config.yaml").read_bytes(), setup.files()

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(config_utils, "save_config", full)
    answer = setup.save()
    assert answer.status_code == 500 and answer.json()["message"].startswith("Not saved. Nothing was changed: ")
    assert (setup.folder / "config.yaml").read_bytes() == before and setup.files() == files
    setup.service.reload_config.assert_not_called()


def test_second_marker_cannot_be_written(setup, monkeypatch):
    before, files, real = setup.stored(), setup.files(), view_change._replace
    (setup.data / "marker_2.jpg").unlink()

    def replace(path, data):
        if path.name == "marker_2.jpg":
            raise OSError(28, "No space left on device")
        return real(path, data)

    monkeypatch.setattr(view_change, "_replace", replace)
    assert setup.save().status_code == 500
    del files["marker_2.jpg"]
    assert setup.stored() == before and setup.files() == files


def test_markers_that_cannot_be_put_back_are_named(setup, monkeypatch):
    before = setup.stored()

    def cannot(*_):
        raise OSError(5, "Input/output error")

    def save(*_):
        monkeypatch.setattr(view_change, "_replace", cannot)
        cannot()

    real = view_change._replace
    monkeypatch.setattr(config_utils, "save_config", save)
    monkeypatch.setattr(
        view_change, "_replace", lambda path, data: (real(path, data), lambda: view_change._replace(path, b""))[1]
    )
    answer = setup.save()
    assert answer.status_code == 500 and "Save the markers again" in answer.json()["message"]
    assert setup.stored() == before


def test_saved_but_not_applied_is_named(setup):
    setup.service.reload_config.side_effect = RuntimeError("the model hangs")
    answer = setup.save()
    assert answer.status_code == 500
    assert answer.json()["message"] == (
        "The correction was saved, but not applied completely: the model hangs. Restart the app."
    )
    assert setup.stored()["detection"]["rotation"] == 18


def test_reference_replaced_while_the_dials_are_searched(setup, monkeypatch):
    """The result for the old image is not used: the new one shows another camera position."""
    real, calls = view_change.dial_centres, []

    def search(image, colour):
        calls.append(1)
        found = real(image, colour)
        if len(calls) == 1:
            setup.reference(photo(lens=-0.15, rotation=-100))
        return found

    monkeypatch.setattr(view_change, "dial_centres", search)
    assert setup.save().json()["regions"] == "check" and len(calls) == 2


def test_reference_replaced_again_and_again(setup, monkeypatch):
    before, count = setup.stored(), iter(range(100))

    def search(image, colour):
        setup.reference(np.full((120, 160 + next(count), 3), 90, np.uint8))
        return np.empty((0, 2))

    monkeypatch.setattr(view_change, "dial_centres", search)
    answer = setup.save()
    assert answer.status_code == 409 and "Nothing was saved" in answer.json()["message"]
    assert setup.stored() == before


def test_boxes_saved_while_the_dials_are_searched(setup, monkeypatch):
    """What is carried comes from the config at the moment of saving."""
    config = setup.stored()
    boxes = config["detection"].pop("analogs")
    setup.store(config)
    real, calls = view_change._read_reference, []

    def read(*args):
        calls.append(args[1])
        found = real(*args)
        if len(calls) == 1:
            config["detection"]["analogs"] = boxes
            (setup.folder / "config.yaml").write_text(yaml.safe_dump(config))
        return found

    monkeypatch.setattr(view_change, "_read_reference", read)
    assert setup.save().json()["regions"] == "moved" and calls == [False, True]
    assert_moved(setup, View(-0.15, 0, 0, 18))


def test_two_saves_at_once(setup):
    async def both():
        await asyncio.gather(
            view_change.change_view({"rotation": 18}), view_change.change_view({"fisheye_correction": -0.15})
        )

    asyncio.run(both())
    assert_moved(setup, View(-0.15, 0, 0, 18))


def test_reading_during_a_save_uses_one_set_of_values(tmp_path):
    """The values change while a picture is corrected: everything is done again with the new ones."""
    old = {"detection": {"rotation": 0, "digits": {"count": 1, "rois": [{"x": 0, "y": 0, "width": 1, "height": 0.5}]}}}
    new = {"detection": {"rotation": 90, "digits": {"count": 1, "rois": [{"x": 0, "y": 0, "width": 1, "height": 1}]}}}
    pipeline = ImagePipeline(old)
    real = pipeline._apply_geometry

    def geometry(image):
        result = real(image)
        pipeline.config = new
        return result

    pipeline._apply_geometry = geometry
    images, _ = pipeline.process_whole_image(jpeg(np.full((60, 80, 3), 120, np.uint8)))
    crop = cv2.imdecode(np.frombuffer(images["digit_1"][0], np.uint8), cv2.IMREAD_COLOR)
    assert crop.shape[:2] == (80, 61)  # the canvas of a rotated picture is rounded up


def test_new_marker_files_are_not_used_before_the_new_config():
    pipeline = ImagePipeline({"detection": {"markers": [{}, {}]}})
    picture = np.zeros((9, 9), np.uint8)
    with patch("watermeter.image_pipeline.Path.exists", return_value=True):
        with patch("watermeter.image_pipeline.cv2.imread", return_value=picture) as read:
            pipeline.keep_markers()
            pipeline._load_marker_templates(2)
            assert read.call_count == 2
            pipeline.invalidate_marker_cache()
            pipeline._load_marker_templates(2)
            assert read.call_count == 4


def test_position_of_the_camera_is_not_touched(setup):
    before = get_camera_position().view
    setup.save()
    assert get_camera_position().view == before
