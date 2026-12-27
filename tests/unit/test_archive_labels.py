"""Dial images that the calibration labels: what is left out, names, deletion and the background run.

The dials are drawn, all values are invented.
"""

import errno
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import pytest

from tests.unit.synthetic_dial import CENTRE, SIZE, render_dial
from watermeter import archive_labels, calibrated_arrows
from watermeter.archive_labels import ArchiveLabels, archived_frames, delete_marked, judge, marked_images, spread
from watermeter.arrow_calibration import DialCalibration, save_calibration
from watermeter.image_filter import labelled_dial_value, parse_name
from watermeter.job_guard import JobRefused
from watermeter.mislabel_detector import confirm_mislabeled
from watermeter.routes.models import bulk_move_to_input_logic
from watermeter.training_import import _open_new

ROIS = [{"x": 0.0, "y": 0.0, "width": 0.5, "height": 1.0}, {"x": 0.5, "y": 0.0, "width": 0.5, "height": 1.0}]
SHIFT = (12.0, -15.0)
EARLIER = "20250101T000000"


def calibration(roi):
    return DialCalibration(
        roi=dict(roi),
        crop_size=SIZE,
        centre=CENTRE,
        ellipse_axes=(234.0, 224.64),
        ellipse_angle=0.0,
        tick_angles=[i * 36.0 for i in range(10)],
        tick_indices=list(range(10)),
        pivot=(CENTRE[0] + SHIFT[0], CENTRE[1] + SHIFT[1]),
        pivot_source="needle_axes",
        n_ticks=10,
    )


class Meter:
    """Two dials side by side, an archive, a calibration and a training folder."""

    def __init__(self, root: Path):
        self.root, self.training, self.count = root, root / "training", 0
        self.labelled = self.training / "arrows" / "ground_truth"
        self.config = {
            "images": {},
            "detection": {"digits": {"count": 0, "rois": []}, "analogs": {"count": 2, "rois": [dict(r) for r in ROIS]}},
            "alignment": {"archive_dir": str(root / "archive")},
            "inference": {"confidence_threshold": 0.8, "calibrated_arrows": {"calibration_file": "cal.json"}},
        }
        self.calibrate()

    def calibrate(self, dials=("analog_1", "analog_2"), created=None):
        rois = self.config["detection"]["analogs"]["rois"]
        known = {d: calibration(rois[int(d[-1]) - 1]) for d in dials}
        save_calibration(self.root / "cal.json", known, {})
        if created:
            text = (self.root / "cal.json").read_text()
            stamp = archive_labels.json.loads(text)["created_at"]
            (self.root / "cal.json").write_text(text.replace(stamp, created))

    def frame(self, slow, fast, data=None):
        self.count += 1
        path = self.root / "archive" / "2026-01-02" / f"{100000 + self.count:06d}_000000.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        if data is None:
            image = cv2.hconcat([render_dial(cv2, v, shift=SHIFT, seed=self.count) for v in (slow, fast)])
            data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 97])[1].tobytes()
        path.write_bytes(data)
        return path

    def put(self, folder, name):
        path = self.labelled / folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return path

    def run(self, busy=lambda: False, labels=None):
        labels = labels or ArchiveLabels()
        labels.reserve("run")
        labels.start(self.config, self.training, busy)
        return finished(labels)

    def marked(self):
        return [path for path, _ in marked_images(self.training)]


def finished(labels):
    until = time.monotonic() + 20
    while labels.active:
        assert time.monotonic() < until
        time.sleep(0.01)
    return labels.status()["result"]


@pytest.fixture
def meter(tmp_path, monkeypatch):
    monkeypatch.setattr(calibrated_arrows, "CALIBRATION_DIR", tmp_path)
    return Meter(tmp_path)


# ----- What is left out -----

ONE, TWO, THREE = "analog_1", "analog_2", "analog_3"


def test_contradiction_leaves_out_the_slower_dial_and_the_fastest_beside_it():
    good, compared = judge({ONE: 3.70, TWO: 4.0}, [ONE, TWO])
    assert good == {} and compared == {ONE: True}
    good, compared = judge({ONE: 3.70, TWO: 4.0, THREE: 0.1}, [ONE, TWO, THREE])
    assert set(good) == {TWO, THREE} and compared == {ONE: True, TWO: False}


@pytest.mark.parametrize("slow, fast", [(3.98, 0.1), (3.02, 9.9), (3.40, 4.0), (3.40, 5.0)])
def test_fitting_dials(slow, fast):
    assert set(judge({ONE: slow, TWO: fast}, [ONE, TWO])[0]) == {ONE, TWO}


def test_dial_that_cannot_be_compared_is_left_out():
    assert judge({ONE: 3.4, TWO: None}, [ONE, TWO]) == ({}, {})
    assert judge({ONE: None, TWO: 4.0}, [ONE, TWO]) == ({TWO: 4.0}, {})
    assert judge({ONE: 3.4}, [ONE])[0] == {ONE: 3.4}  # a single dial has no check


def test_run_labels_with_exact_value_and_class(meter):
    meter.frame(3.4, 4.0)
    result = meter.run()
    assert (result["state"], result["added"], result["skipped"]) == ("done", 2, 0)
    slow = next(p for p in meter.marked() if p.name.startswith(ONE))
    position, reading = parse_name(slow.name)
    assert position == ONE and float(reading) == pytest.approx(3.4, abs=0.05)
    assert slow.name.startswith(f"{ONE}_20260102100001000000_label=")
    assert slow.parent.name == reading[:3]
    assert labelled_dial_value(slow) == float(reading)
    assert cv2.imread(str(slow)).shape[:2] == (SIZE[1], SIZE[0])


def test_poor_needle_and_low_confidence(meter):
    meter.frame(3.4, None)
    result = meter.run()
    assert result["added"] == 0 and result["dials"][ONE]["left_out"] == 1 and result["dials"][TWO]["left_out"] == 1
    meter.frame(3.4, 4.0)
    meter.config["inference"]["confidence_threshold"] = 1.1
    assert meter.run()["added"] == 0


def test_dial_without_a_fitting_calibration(meter):
    """The detector would read it without the calibration and say nothing."""
    meter.frame(3.4, 4.0)
    meter.calibrate(dials=(TWO,))
    result = meter.run()
    assert result["calibrated"] == [TWO] and [p.name[:8] for p in meter.marked()] == [TWO]
    meter.calibrate()
    meter.config["detection"]["analogs"]["rois"][1]["x"] = 0.49
    delete_marked(meter.training)
    assert meter.run()["added"] == 0  # the region of the faster dial has changed, so the slower one is not checked


def test_region_changed_then_calibrated(meter):
    """Frames from before the change are cut with the new region."""
    meter.frame(3.4, 4.0)
    meter.config["detection"]["analogs"]["rois"][0].update(width=0.498)
    meter.calibrate()
    result = meter.run()
    assert result["added"] == 2
    slow = next(p for p in meter.marked() if p.name.startswith(ONE))
    assert cv2.imread(str(slow)).shape[1] < SIZE[0]


def test_calibration_that_does_not_fit_is_named(meter):
    for _ in range(20):
        meter.frame(3.7, 4.0)
    dials = meter.run()["dials"]
    assert (dials[ONE]["contradicts"], dials[ONE]["compared"], dials[ONE]["misfit"]) == (20, 20, True)
    assert dials[ONE]["added"] == dials[TWO]["added"] == 0
    assert dials[TWO]["misfit"] is False


def test_broken_and_missing_images_are_skipped(meter, monkeypatch):
    meter.frame(0, 0, data=b"")
    meter.frame(0, 0, data=b"no image")
    gone = meter.frame(3.4, 4.0)
    meter.frame(3.4, 4.0)
    listed = archived_frames(meter.config)
    monkeypatch.setattr(archive_labels, "archived_frames", lambda _config: listed)
    gone.unlink()
    result = meter.run()
    assert (result["state"], result["skipped"], result["added"]) == ("done", 3, 2)


def test_archive_names_and_spread(meter, tmp_path):
    frame = meter.frame(3.4, 4.0)
    (frame.parent / "notes.jpg").write_bytes(b"x")
    (tmp_path / "archive" / "other").mkdir()
    assert archived_frames(meter.config) == [frame]
    many = list(range(20_000))
    chosen = spread(many)
    assert len(chosen) == len(set(chosen)) == 2000 and (chosen[0], chosen[-1]) == (0, 19_999)
    assert spread(many[:2000]) == many[:2000]


# ----- Only different views -----


def test_second_run_adds_nothing_and_waiting_images_do_not_count(meter):
    for _ in range(5):
        meter.frame(3.4, 4.0)
    meter.frame(3.6, 6.0)
    assert meter.run()["added"] == 4
    before = sorted(p.name for p in meter.marked())
    assert meter.run()["added"] == 0
    assert sorted(p.name for p in meter.marked()) == before

    waiting = meter.training / "arrows" / "input"
    waiting.mkdir(parents=True)
    for path in meter.marked():
        path.rename(waiting / archive_labels.without_mark(path.name))
    assert meter.run()["added"] == 4


# ----- Mark -----

OTHERS = [
    "analog_1_20260102100001000000_label=3.41.jpg",  # collected and labelled by hand
    "analog_1_20260102100001000000_label=3.41_label=3.4.jpg",
    "synth_0001.jpg",
    "photo_by=calibration.jpg",
    "photo_by=calibration-20250101T000000.jpg",
    "analog_1_20260102100001000000_label=3.41_by=calibration-20250101T000000_imported.jpg",
    "analog_1_20260102100001000000_label=3.41_by=calibration-20250101T000000.jpg.tmp",
    "analog_1_20260102100001000000_label=3.4_by=calibration-20250101T000000.jpg",
    "digit_1_20260102100001000000_label=3.41_by=calibration-20250101T000000.jpg",
]
MARKED = f"analog_1_20260102100001000000_label=3.41_by=calibration-{EARLIER}.jpg"


def test_delete_touches_only_exactly_marked_images(meter, tmp_path):
    kept = [meter.put("3.4", name) for name in OTHERS]
    elsewhere = tmp_path / "elsewhere" / MARKED
    elsewhere.parent.mkdir()
    elsewhere.write_bytes(b"x")
    (meter.labelled / "5.0").symlink_to(elsewhere.parent)
    (meter.labelled / "3.4" / MARKED.replace("3.41", "3.42")).symlink_to(elsewhere)
    for other in ("input", "undo"):
        path = meter.training / "arrows" / other / MARKED
        path.parent.mkdir()
        path.write_bytes(b"x")
        kept.append(path)
    marked = [meter.put("3.4", MARKED), meter.put("7.0", MARKED)]
    assert delete_marked(meter.training) == 2
    assert not any(p.exists() for p in marked) and all(p.exists() for p in [*kept, elsewhere])
    assert not (meter.labelled / "7.0").exists() and (meter.labelled / "3.4").is_dir()
    assert delete_marked(tmp_path / "nothing") == 0


def test_new_calibration_replaces_the_images_of_the_earlier_one(meter):
    meter.frame(3.4, 4.0)
    meter.calibrate(created="2025-01-01T00:00:00+00:00")
    assert meter.run()["added"] == 2 and {made for _, made in marked_images(meter.training)} == {EARLIER}
    by_hand = meter.put("3.4", OTHERS[0])
    meter.calibrate()
    result = meter.run()
    assert (result["replaced"], result["added"]) == (2, 2)
    assert EARLIER not in {made for _, made in marked_images(meter.training)} and by_hand.exists()


def test_nothing_is_replaced_before_a_dial_was_read(meter):
    old = meter.put("3.4", MARKED)
    with pytest.raises(JobRefused, match="no archived images"):
        meter.run()
    meter.frame(0, 0, data=b"broken")
    assert meter.run()["skipped"] == 1 and old.exists()
    meter.frame(3.7, 4.0)
    assert meter.run()["replaced"] == 0 and old.exists()
    meter.frame(3.4, 4.0)
    assert meter.run()["replaced"] == 1 and not old.exists()


@pytest.mark.parametrize("way", ["explore", "wrong labels"])
def test_correction_by_hand_is_kept(meter, way):
    from watermeter.label_files import label_image

    meter.frame(3.4, 4.0)
    meter.run()
    image = next(p for p in meter.marked() if p.name.startswith(ONE))
    if way == "explore":
        assert bulk_move_to_input_logic(meter.training, "arrows", image.parent.name, [image.name])["moved_count"] == 1
    else:
        assert confirm_mislabeled("arrows", meter.training, [str(image)])["moved_count"] == 1
    waiting = next((meter.training / "arrows" / "input").glob("*.jpg"))
    assert "by=" not in waiting.name
    assert meter.run()["added"] == 0  # not even before it is labelled again
    stored = label_image(meter.training, "arrows", waiting.name, "5.2")["stored"]
    assert labelled_dial_value(meter.labelled / "5.2" / stored) == 5.2
    assert meter.run()["added"] == 0
    assert delete_marked(meter.training) == 1
    assert (meter.labelled / "5.2" / stored).exists()


def test_imported_image_loses_the_mark(tmp_path):
    for expected in ("analog_1_20260102100001000000_label=3.41", "analog_1_20260102100001000000_label=3.41_imported"):
        with _open_new(tmp_path, Path(MARKED)) as file:
            assert Path(file.name).name == f"{expected}.jpg"


# ----- The run -----


def test_refusals_change_nothing_and_free_the_place(meter, monkeypatch):
    old, labels = meter.put("3.4", MARKED), ArchiveLabels()

    def refused(text):
        with pytest.raises(JobRefused, match=text) as error:
            meter.run(labels=labels)
        assert error.value.status_code == 409 and not labels.active and old.exists()

    refused("no archived images")
    meter.frame(3.4, 4.0)
    monkeypatch.setattr(archive_labels, "lacks_space", lambda _folder: True)
    refused("2 GB")
    meter.config["images"]["process_separate"] = True
    refused("one by one")
    meter.config["images"] = {}
    (meter.root / "cal.json").unlink()
    refused("not calibrated")


def test_only_one_at_a_time(meter):
    meter.frame(3.4, 4.0)
    labels, reading = ArchiveLabels(), threading.Event()
    reading.set()
    labels.reserve("run")
    labels.start(meter.config, meter.training, reading.is_set)
    time.sleep(0.2)
    assert labels.status()["running"] and labels.status()["done"] == 0 and not meter.marked()  # the reading comes first
    for action in ("run", "delete"):
        with pytest.raises(JobRefused):
            labels.reserve(action)
    with pytest.raises(JobRefused):
        labels.refuse_others()
    reading.clear()
    assert finished(labels)["added"] == 2
    labels.refuse_others()


def test_stop_keeps_what_was_saved(meter):
    for i in range(30):
        meter.frame(3.0 + i / 10, i % 10)
    labels = ArchiveLabels()
    assert labels.stop() is False
    labels.reserve("run")
    labels.start(meter.config, meter.training, lambda: labels.status()["done"] == 2 and labels.stop())
    result = finished(labels)
    assert result["state"] == "stopped" and labels.status()["done"] == 2 and result["added"] == len(meter.marked()) == 4


def test_stop_also_ends_the_wait_for_a_reading(meter):
    meter.frame(3.4, 4.0)
    old, labels = meter.put("3.4", MARKED), ArchiveLabels()
    labels.reserve("run")
    labels.start(meter.config, meter.training, lambda: True)
    assert labels.stop() is True
    assert finished(labels)["state"] == "stopped" and old.exists()


def test_full_disk_leaves_no_half_image(meter, monkeypatch):
    meter.frame(3.4, 4.0)
    meter.frame(3.6, 6.0)
    write, written = Path.write_bytes, []

    def cut_off(path, data):
        written.append(path)
        if len(written) > 2:
            write(path, data[: len(data) // 2])
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))
        return write(path, data)

    monkeypatch.setattr(Path, "write_bytes", cut_off)
    result = meter.run()
    assert (result["state"], result["problem"], result["added"]) == ("failed", "No space left on device", 2)
    files = [p for p in meter.labelled.rglob("*") if p.is_file()]
    assert len(files) == 2 and all(cv2.imread(str(p)) is not None for p in files)


def test_space_runs_out_during_the_run(meter, monkeypatch):
    meter.frame(3.4, 4.0)
    answers = iter([False, True])
    monkeypatch.setattr(archive_labels, "lacks_space", lambda _folder: next(answers))
    result = meter.run()
    assert result["state"] == "failed" and "2 GB" in result["problem"] and not meter.marked()


def test_class_folder_that_leads_elsewhere_gets_no_image(meter, tmp_path):
    meter.frame(3.4, 4.0)
    outside = tmp_path / "outside"
    outside.mkdir()
    meter.labelled.mkdir(parents=True)
    for tenth in ("3.3", "3.4"):
        (meter.labelled / tenth).symlink_to(outside)
    assert meter.run()["state"] == "failed"
    assert not list(outside.iterdir())


def test_new_calibration_during_the_run_ends_it(meter):
    meter.frame(3.4, 4.0)
    calls = []

    def calibrating():
        if not calls:
            meter.calibrate(created="2025-01-01T00:00:00+00:00")
        calls.append(1)
        return len(calls) < 3

    result = meter.run(busy=calibrating)
    assert result["state"] == "failed" and "calibrated again" in result["problem"] and not meter.marked()


def test_error_in_the_middle_is_reported_and_frees_the_place(meter, monkeypatch):
    meter.frame(3.4, 4.0)
    monkeypatch.setattr(archive_labels.DialReader, "read", lambda *_: SimpleNamespace(boom=1) + 1)
    result = meter.run()
    assert result["state"] == "failed" and result["problem"]
    assert meter.run()["state"] == "failed"  # and not refused
