"""What a moved camera does to calibration, collection, labelling and readings."""

import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.unit.reading_scenarios import bench, predictions
from tests.unit.test_archive_labels import Meter, finished
from tests.unit.test_calibration_session import ROI, FakeCalibrate
from tests.unit.test_camera_position import DARK, REFERENCE, moved_by, turned
from watermeter import calibrated_arrows, watermeter_service
from watermeter.archive_labels import ArchiveLabels, archived_frames
from watermeter.arrow_calibration import CalibrationError, load_picture, save_calibration
from watermeter.calibrated_arrows import CalibratedArrowDetector, dial_doubts, outdated_because
from watermeter.calibration_session import CalibrationSession, SessionBusy, SessionError
from watermeter.camera_position import CHANGING, FIRST, Picture, get_camera_position
from watermeter.job_guard import JobRefused
from watermeter.recognition import ModelLock, recognize_reading
from watermeter.watermeter_service import WatermeterService

ROOT = Path(__file__).resolve().parents[2]
PRESENT = datetime(2027, 1, 1, 16, 23, 27, tzinfo=timezone.utc)
ONE, TWO = "analog_1", "analog_2"


@pytest.fixture
def meter(tmp_path, monkeypatch):
    monkeypatch.setattr(calibrated_arrows, "CALIBRATION_DIR", tmp_path)
    return Meter(tmp_path)


@pytest.fixture
def camera(tmp_path):
    """A camera with a reference image."""
    take(REFERENCE)
    return get_camera_position()


def take(image, in_use=(FIRST,)):
    camera = get_camera_position()
    camera.reference_path.parent.mkdir(exist_ok=True)
    camera.new_reference(image, set(in_use), lambda: camera.reference_path.write_bytes(image))


def session_of(meter, **options):
    calibrate = options.pop("calibrate", FakeCalibrate())
    session = CalibrationSession(
        meter.root, get_config=lambda: meter.config, calibrate_fn=calibrate, start_thread=False, **options
    )
    session.fake = calibrate
    return session


def collect(session, number=25):
    session.start("frames", 100)
    for _ in range(number):
        session.on_frame(b"jpg", True)
    return session


def files(session):
    return len(list(session.frames_dir.glob("*.jpg")))


# ----- Calibration -----


def calibrated(config):
    return CalibratedArrowDetector.from_config(config).calibrated_ids


def test_calibration_of_an_earlier_version_goes_on(meter, camera):
    assert "picture" not in json.loads((meter.root / "cal.json").read_text())
    assert calibrated(meter.config) == [ONE, TWO]
    take(moved_by(0.1))
    assert calibrated(meter.config) == [ONE, TWO]


def test_not_used_after_a_move_with_the_same_boxes(meter, camera):
    detector = CalibratedArrowDetector.from_config(meter.config)
    take(turned(137))
    assert dial_doubts(meter.config, detector) == ((ONE, TWO), (), "", (), "moved")  # before the next reading
    assert calibrated(meter.config) == []
    take(REFERENCE)
    assert dial_doubts(meter.config, detector).uncalibrated == () and calibrated(meter.config) == [ONE, TWO]


def test_reasons(meter, camera):
    take(moved_by(0.6))
    doc = json.loads((meter.root / "cal.json").read_text())
    assert outdated_because(doc, meter.config) == "question" and calibrated(meter.config) == []
    camera.answer(False)
    assert outdated_because(doc, meter.config) == "shifted" and calibrated(meter.config) == []


def test_rotation_and_lens_are_part_of_the_picture(meter, camera):
    save_calibration(meter.root / "cal.json", {}, {}, picture=camera.picture(meter.config))
    meter.calibrate()
    doc = json.loads((meter.root / "cal.json").read_text())
    (meter.root / "cal.json").write_text(json.dumps({**doc, "picture": camera.picture(meter.config)._asdict()}))
    assert calibrated(meter.config) == [ONE, TWO]
    for name, value in (("rotation", 0.5), ("fisheye_correction", -0.1), ("tilt_x", 2), ("tilt_y", -2)):
        meter.config["detection"][name] = value
        assert calibrated(meter.config) == []
        meter.config["detection"][name] = 0
    assert calibrated(meter.config) == [ONE, TWO]


def test_separate_images_are_not_checked(meter, camera):
    meter.config["images"]["process_separate"] = True
    take(turned(137))
    assert calibrated(meter.config) == [ONE, TWO]


def test_calibration_from_before_the_tilt_was_made_without(meter, camera):
    earlier = {"view": FIRST, "rotation": 0.0, "fisheye": 0.0}
    assert Picture.from_dict(earlier) == Picture(FIRST, 0.0, 0.0, 0.0, 0.0) == camera.picture({})
    made_for = Picture.from_dict(earlier)
    assert camera.mismatch(made_for, camera.picture({"detection": {"tilt_x": 3}})) == "settings"
    assert camera.mismatch(Picture(), camera.picture({"detection": {"rotation": 3}})) == ""  # not known, not checked


# ----- Reading -----


def pictures_of_readings(tmp_path, monkeypatch, *during, **sections):
    """Whole readings on a real service; each of ``during`` happens while one is aligned. Returns what is recognized."""
    seen = []

    async def recognize(inference, config, images, rois, picture):
        seen.append(picture)
        return predictions(("0", "1", "2"), ("3.0", "0.0", "0.0", "0.0"))

    async def scenario():
        with bench(tmp_path, monkeypatch, **sections) as b:
            monkeypatch.setattr(watermeter_service, "recognize_reading", recognize)
            for action in during:
                b.camera_works()
                aligned = b.service.process_whole_image.return_value

                def align(_image, action=action, aligned=aligned):
                    action()
                    return aligned

                b.service.process_whole_image = align
                await b.service.process_reading()
            return b.service.config

    config = asyncio.run(scenario())
    return seen, config


@pytest.mark.parametrize("first, second", [(REFERENCE, turned(137)), (turned(137), REFERENCE)], ids=["away", "back"])
def test_new_reference_during_the_alignment_of_a_reading(camera, tmp_path, monkeypatch, first, second):
    take(first)
    seen, config = pictures_of_readings(tmp_path, monkeypatch, lambda: None, lambda: take(second), lambda: None)
    before, present = seen[0], camera.picture(config)
    assert before != present and seen == [before, CHANGING, present]


def test_separate_images_have_no_picture(camera, tmp_path, monkeypatch):
    seen, _ = pictures_of_readings(tmp_path, monkeypatch, lambda: None, images={"process_separate": True})
    assert seen == [None]


def test_recognition_hands_the_picture_to_the_detector(meter, camera):
    from watermeter.inference import InferenceService

    service = InferenceService.__new__(InferenceService)
    service.lock = ModelLock()
    service._arrows_classifier = CalibratedArrowDetector.from_config(meter.config)
    service.predict_from_bytes = lambda *a, **k: {"class": "1", "confidence": 1.0}
    rois = calibrated_arrows.analog_rois_from_config(meter.config)
    for picture, fitting in ((camera.picture(meter.config), [ONE, TWO]), (CHANGING, []), (None, [ONE, TWO])):
        asyncio.run(recognize_reading(service, {}, {ONE: (b"", "arrows")}, rois, picture))
        assert service._arrows_classifier.calibrated_ids == fitting


def test_no_calibration_fits_while_the_reference_is_stored(camera):
    seen = []
    camera.new_reference(turned(137), {FIRST}, lambda: seen.append(camera.picture({})))
    assert seen == [CHANGING] and camera.mismatch(Picture(), CHANGING) == "changing"
    assert camera.picture({}) != CHANGING


# ----- Collection -----


def test_collection_goes_on_if_the_camera_is_unmoved(meter, camera):
    session = collect(session_of(meter))
    take(moved_by(0.1))
    session.camera_changed()
    session.on_frame(b"jpg", True)
    assert session.status()["collecting"] and files(session) == 26 and session.status()["frames_usable"]


def test_move_ends_the_collection_and_deletes_nothing(meter, camera):
    session = collect(session_of(meter))
    take(turned(137))
    session.camera_changed()
    status = session.status()
    assert (status["collecting"], status["stop_reason"]) == (False, "the camera was moved")
    assert files(session) == 25 and not status["frames_usable"] and not session.fake.calls
    with pytest.raises(SessionError, match="earlier camera position"):
        session.run()
    session.start("frames", 50)
    assert files(session) == 0 and session.frames_usable and session.view == camera.view


def test_move_ends_the_collection_even_without_notice(meter, camera):
    session = collect(session_of(meter))
    take(turned(137))
    session.on_frame(b"jpg", True)
    assert not session.status()["collecting"] and files(session) == 25


def test_collection_waits_for_the_answer(meter, camera):
    session = collect(session_of(meter))
    take(moved_by(0.6))
    session.camera_changed()
    session.on_frame(b"jpg", True)
    assert session.status()["collecting"] and files(session) == 25
    camera.answer(False)
    session.camera_changed()
    session.on_frame(b"jpg", True)
    assert session.status()["collecting"] and files(session) == 26


def test_answer_yes_ends_the_collection(meter, camera):
    session = collect(session_of(meter))
    take(moved_by(0.6))
    camera.answer(True)
    session.camera_changed()
    assert not session.status()["collecting"] and files(session) == 25


def test_starting_closes_the_question(meter, camera):
    session = collect(session_of(meter))
    session.stop()
    take(moved_by(0.6))
    with pytest.raises(SessionBusy, match="whether the camera was moved"):
        session.run()
    session.start("frames", 50)
    assert camera.question is None and not camera.same_position(FIRST) and session.frames_usable


def test_turned_back_the_images_count_again(meter, camera):
    session = collect(session_of(meter))
    take(turned(137))
    session.camera_changed()
    take(REFERENCE)
    session.run()
    assert session.status()["job"]["state"] == "done"


def test_correction_saved_during_the_collection(meter, camera):
    """The images are raw: collecting goes on, and the calibration uses all of them with the new values."""
    session = collect(session_of(meter))
    detection = {**meter.config["detection"], "rotation": 18.5, "fisheye_correction": -0.15, "tilt_x": 3}
    meter.config = {**meter.config, "detection": detection}
    session.camera_changed()
    session.on_frame(b"jpg", True)
    status = session.status()
    assert status["collecting"] and status["frames_usable"] and files(session) == 26
    session.stop()
    session.run()
    assert session.status()["job"]["state"] == "done" and files(session) == 26
    assert load_picture(meter.root / "cal.json") == camera.picture(meter.config) == Picture(FIRST, 18.5, -0.15, 3.0)


# ----- Calibration job -----


def test_saved_with_its_picture(meter, camera):
    meter.config["detection"]["rotation"] = 18.5
    session = collect(session_of(meter))
    session.run()
    assert load_picture(meter.root / "cal.json") == Picture(FIRST, 18.5, 0.0)


@pytest.mark.parametrize("change", ["reference", "rotation"])
def test_result_is_discarded_if_the_picture_changes_meanwhile(meter, camera, change):
    class Meanwhile(FakeCalibrate):
        def __call__(self, *args, **kwargs):
            if change == "reference":
                take(turned(137))
            else:
                meter.config = {**meter.config, "detection": {**meter.config["detection"], "rotation": 3}}
            return super().__call__(*args, **kwargs)

    before = (meter.root / "cal.json").read_bytes()
    session = collect(session_of(meter, calibrate=Meanwhile()))
    session.run()
    job = session.status()["job"]
    assert job["state"] == "failed" and "changed meanwhile" in job["message"]
    assert (meter.root / "cal.json").read_bytes() == before


def test_outdated_calibration_is_no_comparison(meter, camera):
    session = collect(session_of(meter))
    session.run()
    take(moved_by(0.6))
    camera.answer(False)
    session.run()
    assert [call["previous"] is None for call in session.fake.calls] == [False, True]


def centres(meter):
    return json.loads((meter.root / "cal.json").read_text())["pivot_overrides"]


def test_centre_of_an_earlier_picture_is_dropped_and_named(meter, camera):
    session = collect(session_of(meter))
    session.set_pivot_override(TWO, 10, 20)
    assert set(centres(meter)) == {TWO} and "picture" not in centres(meter)[TWO]
    take(turned(137))
    session.camera_changed()
    collect(session)
    session.stop()
    session.set_pivot_override(ONE, 30, 40)
    saved = json.loads((meter.root / "cal.json").read_text())
    assert set(saved["pivot_overrides"]) == {ONE} and saved["report"]["dropped_centres"] == [TWO]


def test_centre_that_waits_from_an_earlier_picture(meter, camera):
    session = collect(session_of(meter, calibrate=FakeCalibrate(error=CalibrationError("x"))))
    session.set_pivot_override(TWO, 10, 20)  # fails, so the centre waits
    take(turned(137))
    session.camera_changed()
    session._calibrate = FakeCalibrate()
    collect(session)
    session.run()
    assert centres(meter) == {}
    assert json.loads((meter.root / "cal.json").read_text())["report"]["dropped_centres"] == [TWO]


# ----- Archive -----


def archive(meter, number, when):
    """Empty archived images with the local time in their name."""
    for second in range(number):
        taken = datetime.fromtimestamp(when.timestamp() + second)
        path = meter.root / "archive" / taken.strftime("%Y-%m-%d") / taken.strftime("%H%M%S_000000.jpg")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


@pytest.fixture(params=["UTC", "Europe/Vienna"])
def zone(request, monkeypatch):
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def start_labels(meter):
    labels = ArchiveLabels()
    labels.reserve("run")
    labels.start(meter.config, meter.training, lambda: False)
    return labels


def test_only_images_since_the_move_are_labelled(meter, camera, zone, monkeypatch):
    archive(meter, 3, datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc))
    archive(meter, 2, datetime(2027, 1, 1, 0, 30, tzinfo=timezone.utc))
    assert start_labels(meter).status()["total"] == 5
    monkeypatch.setattr(camera, "_clock", lambda: datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc))
    take(turned(137))
    with pytest.raises(JobRefused, match="camera was moved after the calibration"):
        start_labels(meter)
    save_picture(meter)
    labels = start_labels(meter)
    assert labels.status()["total"] == 2
    finished(labels)


def save_picture(meter):
    """As if the dials had been calibrated again."""
    doc = json.loads((meter.root / "cal.json").read_text())
    doc["picture"] = get_camera_position().picture(meter.config)._asdict()
    (meter.root / "cal.json").write_text(json.dumps(doc))


def test_no_image_since_the_move(meter, camera):
    meter.frame(3.4, 4.0)
    marked = meter.put("3.4", "analog_1_20260102100001000000_label=3.40_by=calibration-20250101T000000.jpg")
    take(turned(137))
    save_picture(meter)
    with pytest.raises(JobRefused, match="before the camera was moved"):
        start_labels(meter)
    assert marked.exists()


def test_question_refuses_labelling(meter, camera):
    meter.frame(3.4, 4.0)
    take(moved_by(0.6))
    with pytest.raises(JobRefused, match="whether the camera was moved"):
        start_labels(meter)


def test_move_ends_a_run(meter, camera):
    for _ in range(3):
        meter.frame(3.4, 4.0)
    calls = []

    def busy():
        calls.append(1)
        if len(calls) == 2:
            take(turned(137))
        return False

    result = meter.run(busy)
    assert result["state"] == "failed" and "another view" in result["problem"] and result["added"] == 2
    assert len(meter.marked()) == 2


def test_calibration_from_the_archive(test_client, mock_service, meter, camera, monkeypatch):
    from watermeter.routes import calibration

    mock_service.config = meter.config
    meter.config["inference"]["arrows_mode"] = "opencv"
    used = []

    def calibrate(*args, **kwargs):
        used.append(kwargs.get("files"))
        return {}, {"frames": 1}

    monkeypatch.setattr(calibration, "calibrate_from_archive", calibrate)
    meter.frame(3.4, 4.0)
    assert test_client.post("/api/arrows/calibrate").status_code == 200
    take(moved_by(0.6))
    assert test_client.post("/api/arrows/calibrate").status_code == 409
    camera.answer(True)
    assert test_client.post("/api/arrows/calibrate").status_code == 200
    assert used == [None, []] and load_picture(meter.root / "cal.json").view == camera.view


def test_script_uses_the_state_beside_the_reference(meter, camera, tmp_path):
    meter.frame(3.4, 4.0)
    take(turned(137))
    config = tmp_path / "config.yaml"
    config.write_text(json.dumps(meter.config))
    result = subprocess.run(
        [sys.executable, "scripts/calibrate_arrows.py", "--config", str(config), "--reference"]
        + [str(camera.reference_path), "--archive-dir", str(tmp_path / "archive")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "1 images from before the camera was moved are left out" in result.stderr
    assert "there are no images to calibrate with" in result.stderr


# ----- First start after the update -----


def old_install(meter, state, reference=REFERENCE):
    """What the version before wrote, and the service that finds it."""
    camera = get_camera_position()
    camera.reference_path.parent.mkdir(exist_ok=True)
    camera.reference_path.write_bytes(reference)
    os.utime(camera.reference_path, (PRESENT.timestamp(), PRESENT.timestamp()))
    (meter.root / "calibration_collection.json").write_text(json.dumps(state))
    service = WatermeterService.__new__(WatermeterService)
    service.config = meter.config
    service.calibration_session = session_of(meter)
    return service


def frames(meter, *images):
    folder = meter.root / "calibration_frames"
    folder.mkdir()
    for number in range(24):
        (folder / f"{number:03d}.jpg").write_bytes(images[number % len(images)])


JOB = {"state": "idle", "started_at": None, "finished_at": None, "message": None, "progress": None}
CENTRE = {ONE: {"pivot": [134.1, 146.7], "roi": ROI}}
RUNNING = {
    "collecting": True,
    "started_at": "2027-01-01T17:07:00+00:00",
    "target": {"type": "hours", "value": 24.0},
    "frames": 24,
    "stored": 24,
    "stop_reason": None,
    "last_frame_at": "2027-01-01T18:00:00+00:00",
    "job": {**JOB, "state": "failed", "message": "no aligned frames"},
    "pending_overrides": CENTRE,
}


@pytest.mark.parametrize("image", [REFERENCE, turned(137)], ids=["fits", "even if the images do not fit"])
def test_running_collection_goes_on_after_the_update(meter, image):
    """Started with the version before, after the camera was moved; centres set by hand wait for its calibration."""
    meter.config["detection"]["analogs"]["rois"][0] = dict(ROI)
    frames(meter, image)
    service = old_install(meter, RUNNING)
    service.start_camera_position()
    session = service.calibration_session
    status = session.status()
    assert status["collecting"] and status["frames_usable"] and session.view == FIRST
    assert session.pending_overrides == CENTRE and get_camera_position().question is None
    clock = datetime(2027, 1, 2, 17, 6, tzinfo=timezone.utc)
    session._clock = lambda: clock
    session.on_frame(image, True)
    assert session.status()["collecting"] and files(session) == 25
    clock = datetime(2027, 1, 2, 17, 8, tzinfo=timezone.utc)
    session.on_frame(image, True)
    assert session.status()["job"]["state"] == "done"
    assert session.fake.calls[0]["pivot_overrides"] == CENTRE and centres(meter) == CENTRE
    assert "dropped_centres" not in session.fake.report
    assert load_picture(meter.root / "cal.json").view == FIRST


def test_calibration_of_the_version_before_stays_in_use(meter):
    """The collection has ended and the version before has calibrated."""
    frames(meter, REFERENCE)
    done = {**RUNNING, "collecting": False, "stop_reason": "target reached", "pending_overrides": {}}
    before = (meter.root / "cal.json").read_bytes()
    service = old_install(meter, {**done, "job": {**JOB, "state": "done"}})
    service.start_camera_position()
    detector = CalibratedArrowDetector.from_config(meter.config)
    assert detector.calibrated_ids == [ONE, TWO] and dial_doubts(meter.config, detector).uncalibrated == ()
    assert service.calibration_session.status()["frames_usable"]
    assert (meter.root / "cal.json").read_bytes() == before


def test_reported_install(meter):
    """Images from before the move: they are named as such, and the old calibration is not touched."""
    frames(meter, turned(137))
    service = old_install(meter, {**RUNNING, "collecting": False, "pending_overrides": {}})
    for number, image in enumerate([turned(137)] * 4 + [DARK] * 6 + [turned(16), REFERENCE]):
        archive(meter, 1, datetime(2026, 12, 20 + number, 8, tzinfo=timezone.utc))
        archived_frames(meter.config)[-1].write_bytes(image)
    archive(meter, 2, datetime(2027, 1, 1, 18, tzinfo=timezone.utc))
    service.start_camera_position()
    assert not service.calibration_session.frames_usable and files(service.calibration_session) == 24
    assert get_camera_position().since == PRESENT
    from watermeter.archive_labels import frames_since_move

    usable, earlier = frames_since_move(meter.config)
    assert (len(usable), earlier) == (2, 12)


def test_start_never_fails(meter, monkeypatch):
    service = old_install(meter, RUNNING)
    monkeypatch.setattr(type(get_camera_position()), "start", MagicMock(side_effect=RuntimeError("x")))
    service.start_camera_position()


def test_app_checks_before_the_first_reading():
    source = (ROOT / "watermeter" / "app.py").read_text()
    assert source.index("service.start_camera_position") < source.index("service.start_mqtt()")
