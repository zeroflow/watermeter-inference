"""Was the camera moved? Comparison of two reference images, and what belongs to which position afterwards."""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
import pytest

from watermeter import camera_position
from watermeter.camera_position import FIRST, MOVED, UNMOVED, CameraPosition, Picture, shift

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "meter_snapshot.jpg"
PICTURE = cv2.imread(str(FIXTURE))
HEIGHT, WIDTH = PICTURE.shape[:2]
START = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)


def jpg(image):
    return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()


def moved_by(percent, image=PICTURE):
    """The picture shifted to the right by a share of its longer side."""
    height, width = image.shape[:2]
    way = percent / 100 * max(height, width)
    matrix = np.float32([[1, 0, way], [0, 1, 0]])
    return jpg(cv2.warpAffine(image, matrix, (width, height), borderMode=cv2.BORDER_REPLICATE))


def turned(degrees, image=PICTURE):
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), degrees, 1)
    return jpg(cv2.warpAffine(image, matrix, (width, height)))


REFERENCE = jpg(PICTURE)
DARK = jpg((PICTURE * 0.03).astype(np.uint8))


# ----- Comparison -----


def _noisy():
    noise = np.random.default_rng(1).normal(0, 4, PICTURE.shape)
    return jpg(np.clip(PICTURE * 0.7 + noise, 0, 255).astype(np.uint8))


@pytest.mark.parametrize("image", [REFERENCE, _noisy(), moved_by(0.15)], ids=["same", "noise, darker", "0.15 %"])
def test_unmoved(image):
    assert shift(REFERENCE, image) <= UNMOVED


@pytest.mark.parametrize("percent", [0.5, 1.8])
def test_between_the_limits(percent):
    assert UNMOVED < shift(REFERENCE, moved_by(percent)) <= MOVED
    assert shift(REFERENCE, moved_by(percent)) == pytest.approx(percent, abs=0.1)


@pytest.mark.parametrize(
    "image",
    [moved_by(2.3), turned(137), turned(180), jpg(cv2.resize(PICTURE, None, fx=0.6, fy=0.6))],
    ids=["2.3 %", "137 degrees", "180 degrees", "other size"],
)
def test_moved(image):
    assert shift(REFERENCE, image) > MOVED


def test_the_longer_side_counts():
    upright = cv2.rotate(PICTURE, cv2.ROTATE_90_CLOCKWISE)
    assert shift(jpg(upright), moved_by(1.0, upright)) == pytest.approx(1.0, abs=0.1)


@pytest.mark.parametrize(
    "image",
    [DARK, jpg(np.zeros_like(PICTURE)), jpg(np.full_like(PICTURE, 200)), b"no image", b"", jpg(PICTURE[:12, :12])],
    ids=["dark", "black", "plain", "broken", "empty", "tiny"],
)
def test_not_comparable(image):
    assert shift(REFERENCE, image) is None
    assert shift(image, REFERENCE) is None


def test_mirrored_is_not_unmoved():
    way = shift(REFERENCE, jpg(cv2.flip(PICTURE, 1)))
    assert way is None or way > MOVED


# ----- State -----


class Camera:
    """A position with its files; every new reference is taken an hour later."""

    def __init__(self, data: Path):
        self.data, self.now, self.in_use = data, START, {FIRST}
        self.restart()

    def restart(self):
        self.position = CameraPosition(self.data, clock=lambda: self.now)

    def take(self, image, store=None):
        self.now += timedelta(hours=1)
        reference = self.data / "reference_raw.jpg"
        self.position.new_reference(image, self.in_use, store or (lambda: reference.write_bytes(image)))
        return self.position.view

    def start(self, collected=(), archived=()):
        outdated = []
        self.position.start(self.in_use, lambda: list(collected), lambda _: list(archived), lambda: outdated.append(1))
        return bool(outdated)

    def state(self):
        return json.loads((self.data / "camera_position.json").read_text())

    def images(self):
        return {p.stem for p in (self.data / "camera_views").iterdir()}

    def usable(self, view=FIRST):
        return self.position.same_position(view)


@pytest.fixture
def camera(tmp_path):
    camera = Camera(tmp_path / "data")
    camera.data.mkdir(exist_ok=True)
    camera.take(REFERENCE)
    return camera


def test_first_reference_of_all(camera):
    assert camera.position.view == FIRST and camera.position.question is None and camera.position.since is None
    assert camera.images() == {FIRST}


def test_unmoved_keeps_everything(camera):
    assert camera.take(moved_by(0.15)) == FIRST
    assert camera.position.question is None and camera.position.since is None
    assert (camera.data / "camera_views" / "first.jpg").read_bytes() == REFERENCE  # stays the yardstick


def test_small_steps_add_up(camera):
    views = [camera.take(moved_by(percent)) for percent in (0.15, 0.6)]
    assert views[0] == FIRST and views[1] != FIRST and camera.position.question


def test_after_a_move(camera):
    view = camera.take(turned(137))
    assert view != FIRST and camera.position.question is None and not camera.usable()
    assert camera.position.since == camera.now
    assert camera.images() == {FIRST, view}


def test_several_images_while_adjusting_then_turned_back(camera):
    for degrees in (137, 120, 90):
        view = camera.take(turned(degrees))
    assert camera.images() == {FIRST, view}  # the ones in between are gone
    assert camera.take(moved_by(0.1)) == FIRST
    assert camera.usable() and camera.position.question is None
    assert camera.position.since == camera.now  # the archive holds images from in between


@pytest.mark.parametrize("image, reason", [(moved_by(0.6), "shifted"), (DARK, "unknown")])
def test_unclear_asks_and_survives_a_restart(camera, image, reason):
    camera.take(image)
    camera.restart()
    assert camera.position.question["reason"] == reason and not camera.usable()


def test_answer_no(camera):
    view = camera.take(moved_by(0.6))
    assert camera.position.answer(False, view) is True
    assert camera.usable() and camera.position.question is None and camera.position.since is None
    assert camera.position.view == view
    camera.restart()
    assert camera.usable()
    assert camera.take(moved_by(0.65)) == view  # compared with the new view now


def test_answer_yes(camera):
    view = camera.take(moved_by(0.6))
    assert camera.position.answer(True, view) is True
    assert not camera.usable() and camera.position.question is None and camera.position.since == camera.now


def test_answer_to_another_question(camera):
    old = camera.take(moved_by(0.6))
    camera.take(moved_by(1.5))
    assert camera.position.answer(False, old) is False and camera.position.question
    camera.position.answer(True)
    assert camera.position.answer(False) is False


def test_dark_image_then_a_good_one(camera):
    camera.take(DARK)
    assert camera.take(REFERENCE) == FIRST
    assert camera.position.question is None and camera.position.since is None and camera.usable()


def test_dark_image_then_moved(camera):
    camera.take(DARK)
    camera.take(turned(137))
    assert camera.position.question is None and not camera.usable()


def test_same_unclear_image_again_keeps_the_question(camera):
    view = camera.take(moved_by(0.6))
    since = camera.position.since
    assert camera.take(moved_by(0.6)) == view and camera.position.question and camera.position.since == since


def test_nothing_at_stake_nothing_asked(camera):
    camera.in_use = set()
    camera.take(moved_by(0.6))
    assert camera.position.question is None and camera.position.since == camera.now
    assert len(camera.images()) == 1


def test_nothing_is_asked_about_a_position_without_images(camera):
    camera.take(turned(137))
    camera.take(DARK)
    assert camera.position.question is None and not camera.usable()
    assert camera.take(REFERENCE) == FIRST


def test_never_more_than_four_images(camera):
    second = camera.take(moved_by(0.6))
    camera.position.answer(False)
    camera.in_use = {FIRST, second}
    camera.take(moved_by(1.2))
    camera.take(turned(40))
    camera.take(turned(137))
    assert len(camera.images()) == 3 and {FIRST, second} < camera.images()
    camera.take(moved_by(1.3))
    assert len(camera.images()) <= 4 and camera.position.question


def test_why_a_calibration_does_not_fit(camera):
    config = {"detection": {"rotation": 18.5}}
    position = camera.position
    now = position.picture(config)
    assert now == Picture(FIRST, 18.5, 0.0)
    assert position.mismatch(Picture(), now) == ""  # a file of an earlier version
    assert position.mismatch(now, now) == ""
    assert position.mismatch(Picture(FIRST, 18.0, 0.0), now) == "settings"
    assert position.mismatch(Picture(FIRST, 18.5, -0.1), now) == "settings"
    camera.take(moved_by(0.6))
    assert position.mismatch(now, position.picture(config)) == "question"
    position.answer(False)
    assert position.mismatch(now, position.picture(config)) == "shifted"
    camera.take(turned(137))
    assert position.mismatch(now, position.picture(config)) == "moved"


# ----- Faults -----


def _full():
    raise OSError(28, "No space left on device")


def test_reference_cannot_be_stored(camera):
    before = camera.state()
    with pytest.raises(OSError):
        camera.take(turned(137), store=_full)
    assert camera.state() == before and camera.usable() and camera.images() == {FIRST}
    camera.restart()
    camera.start()
    assert camera.usable()


@pytest.mark.parametrize("broken", ["write_json", "image"])
def test_state_cannot_be_stored(camera, monkeypatch, broken):
    if broken == "image":
        monkeypatch.setattr(CameraPosition, "_store_image", lambda *a: _full())
    else:
        monkeypatch.setattr(camera_position, "write_json", lambda *a: _full())
    stored = []
    with pytest.raises(OSError):
        camera.take(turned(137), store=lambda: stored.append(1))
    assert not stored and camera.usable()


def test_end_between_state_and_reference(camera):
    def ends():
        raise SystemExit

    camera.take(moved_by(0.1))
    state = camera.state()
    with pytest.raises(SystemExit):
        camera.take(turned(137), store=ends)
    # as if nothing had been rolled back
    other = {**state, "reference": "other", "view": "0" * 12}
    other["views"] = {**state["views"], "0" * 12: {"position": "0" * 12}}
    (camera.data / "camera_position.json").write_text(json.dumps(other))
    (camera.data / "camera_views" / f"{'0' * 12}.jpg").write_bytes(turned(137))
    camera.restart()
    assert not camera.usable()
    camera.start()
    assert camera.position.view == FIRST and camera.usable()


def test_reference_replaced_from_outside(camera):
    (camera.data / "reference_raw.jpg").write_bytes(turned(137))
    camera.restart()
    camera.start()
    assert not camera.usable() and camera.position.since is not None


@pytest.mark.parametrize(
    "content", ["{", "[]", "{}", '{"version": 2}', '{"version": 1, "view": "../x", "views": {"../x": {"position": "a"}}}']
)
@pytest.mark.parametrize("image, known", [(REFERENCE, True), (turned(137), False)], ids=["same", "moved"])
def test_damaged_file(camera, content, image, known):
    (camera.data / "reference_raw.jpg").write_bytes(image)
    (camera.data / "camera_position.json").write_text(content)
    camera.restart()
    assert not camera.usable()  # not before it was compared
    camera.start()
    assert camera.usable() is known and camera.position.since is not None
    assert (camera.data / "camera_position.json.damaged").exists() and FIRST in camera.images()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_file_that_cannot_be_read(camera):
    (camera.data / "camera_position.json").chmod(0)
    camera.restart()
    assert not camera.usable()
    camera.start()
    assert camera.usable() and FIRST in camera.images()


def test_read_only_disk_at_the_update(old_install, monkeypatch):
    monkeypatch.setattr(camera_position, "write_json", lambda *a: _full())
    with pytest.raises(OSError):
        old_install.start()
    assert old_install.position.view == FIRST and old_install.usable()


def test_state_file_gone_but_images_known(camera):
    camera.take(turned(137))
    (camera.data / "camera_position.json").unlink()
    camera.restart()
    camera.start()
    assert not camera.usable()


def test_unreadable_image_of_a_view(camera):
    (camera.data / "camera_views" / "first.jpg").unlink()
    camera.take(REFERENCE)
    assert camera.position.question["reason"] == "unknown"


# ----- First start after the update -----


@pytest.fixture
def old_install(tmp_path):
    camera = Camera(tmp_path / "data")
    camera.data.mkdir(exist_ok=True)
    reference = camera.data / "reference_raw.jpg"
    reference.write_bytes(REFERENCE)
    os.utime(reference, (START.timestamp(), START.timestamp()))
    return camera


def _files(folder, images):
    folder.mkdir()
    for number, image in enumerate(images):
        (folder / f"{number:03d}.jpg").write_bytes(image)
    return sorted(folder.iterdir())


def test_update_keeps_what_fits(old_install, tmp_path):
    crept = _files(tmp_path / "frames", [moved_by(0.5)] * 4)
    assert old_install.start(crept, crept) is False
    position = old_install.position
    assert position.view == FIRST and position.since is None and position.question is None
    assert position.mismatch(Picture(), position.picture({})) == ""


def test_update_after_a_move(old_install, tmp_path):
    frames = _files(tmp_path / "frames", [DARK, turned(137), turned(137)])
    assert old_install.start(frames, frames) is True
    assert old_install.position.since == START


def test_update_finds_the_move_among_other_archived_images(old_install, tmp_path):
    """Earlier view, then only the housing, then the camera being adjusted, and the last one already as it is now."""
    images = [turned(137)] * 6 + [DARK] * 9 + [turned(16), REFERENCE]
    old_install.start([], _files(tmp_path / "archive", images))
    assert old_install.position.since == START


def test_update_with_unclear_images_changes_nothing(old_install, tmp_path):
    frames = _files(tmp_path / "frames", [DARK] * 3)
    assert old_install.start(frames, frames) is False
    assert old_install.position.since is None


def test_update_without_reference(tmp_path):
    camera = Camera(tmp_path / "data")
    assert camera.start() is False
    assert not (camera.data / "camera_position.json").exists() and camera.position.view == FIRST
    camera.data.mkdir(exist_ok=True)
    assert camera.take(REFERENCE) == FIRST


def test_only_the_first_start_compares(old_install, monkeypatch):
    old_install.start()
    old_install.restart()
    monkeypatch.setattr(camera_position, "shift", lambda *a: pytest.fail("compared again"))
    old_install.start([FIXTURE], [FIXTURE])


def test_failing_checks_do_not_stop_the_update(old_install):
    def fail(*_):
        raise OSError("gone")

    old_install.position.start({FIRST}, fail, fail, fail)
    assert old_install.position.view == FIRST and old_install.state()["reference"]


def test_new_reference_although_the_start_failed(old_install, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(camera_position, "write_json", lambda *a: _full())
        m.setattr(CameraPosition, "_store_image", lambda *a: _full())
        with pytest.raises(OSError):
            old_install.start()
    assert old_install.position.mismatch(Picture(), old_install.position.picture({})) == ""
    old_install.take(turned(137))
    assert not old_install.usable()
