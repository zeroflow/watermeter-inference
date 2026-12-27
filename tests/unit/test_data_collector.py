"""The collection of training images: what it keeps, its file names, and when it pauses."""

import logging
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.templating import Jinja2Templates

from tests.unit.test_image_filter import TIME, dial, digit, put
from watermeter import data_collector, image_filter, label_files, training_images
from watermeter.data_collector import MIN_FREE_BYTES, lacks_space
from watermeter.routes import pages
from watermeter.training_images import TrainingImages


def config_for(folder, **low_confidence):
    return {
        "images": {"process_separate": False},
        "detection": {"digits": {"rois": [{}]}, "analogs": {"rois": [{}, {}]}},
        "inference": {"confidence_threshold": 0.6},
        "low_confidence": {"save_enabled": True, "save_rate_limit": 0, "save_path": str(folder), **low_confidence},
    }


def reading(confidence=0.9, **positions):
    """Predictions from ``position=(class, image)``."""
    return {
        p: {
            "id": p,
            "class": c,
            "confidence": confidence,
            "model": "digits" if p.startswith("digit") else "arrows",
            "image_bytes": image,
        }
        for p, (c, image) in positions.items()
    }


def names(folder):
    """Without the times."""
    return sorted("_".join(p.stem.split("_")[:2] + p.stem.split("_")[3:]) for p in folder.rglob("*.jpg"))


def test_there_is_no_limit_per_class(tmp_path):
    images = TrainingImages({"enabled": True, "quota_per_class": 1, "dedup_threshold": 64})
    for i in range(12):
        images.save(config_for(tmp_path), reading(digit_1=("5", digit(moved=i * 0.06))))
    assert names(tmp_path) == ["digit_1_label=5"] * 12
    assert images.error is None


def test_standing_meter_is_collected_once(tmp_path):
    images = TrainingImages({"enabled": True})
    for seed in range(5):
        images.save(
            config_for(tmp_path), reading(digit_1=("5", digit(seed=seed)), analog_1=("3.47", dial(3.47, seed)))
        )
    images.save(config_for(tmp_path), reading(analog_1=("3.60", dial(3.6)), analog_2=("3.47", dial(3.47))))
    assert names(tmp_path) == ["analog_1_label=3.47", "analog_1_label=3.60", "analog_2_label=3.47", "digit_1_label=5"]


@pytest.mark.parametrize(
    "predicted, stored", [("3.47", "3.47"), ("3", "3.0"), ("3.5", "3.5"), ("NaN", "NaN"), ("0.0", "0.0")]
)
def test_name_keeps_an_exact_reading(tmp_path, predicted, stored):
    TrainingImages({"enabled": True}).save(config_for(tmp_path), reading(analog_1=(predicted, dial(3))))
    assert names(tmp_path) == [f"analog_1_label={stored}"]


def test_filter_switched_off(tmp_path):
    images = TrainingImages({"enabled": True, "dedup_enabled": False})
    for _ in range(3):
        images.save(config_for(tmp_path), reading(digit_1=("5", digit())))
    assert len(names(tmp_path)) == 3


def test_labelled_and_deleted_images_do_not_come_back(tmp_path):
    images, now = TrainingImages({"enabled": True}), reading(digit_1=("5", digit()), analog_1=("3.47", dial(3.47)))
    images.save(config_for(tmp_path), now)
    waiting = {p.name.split("_")[0]: p.name for p in tmp_path.rglob("*.jpg")}
    label_files.label_image(tmp_path, "arrows", waiting["analog"], "3.4")
    label_files.delete_image(tmp_path, "digits", waiting["digit"])
    images.save(config_for(tmp_path), now)
    assert not list(tmp_path.glob("*/input/*.jpg"))
    TrainingImages({"enabled": True}).save(config_for(tmp_path), now)  # restart: only the deleted one is forgotten
    assert [p.parent.parent.name for p in tmp_path.glob("*/input/*.jpg")] == ["digits"]


def test_failed_image_does_not_count_as_seen(tmp_path, monkeypatch):
    images = TrainingImages({"enabled": True})

    def full(*args):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(data_collector, "save_image", full)
        images.save(config_for(tmp_path), reading(digit_1=("5", digit())))
        assert images.error == "No space left on device"
    images.save(config_for(tmp_path), reading(digit_1=("5", digit())))
    assert images.error is None and len(names(tmp_path)) == 1


def test_broken_crop_is_collected(tmp_path):
    images = TrainingImages({"enabled": True})
    images.save(config_for(tmp_path), reading(digit_1=("5", b"no image"), digit_2=("5", digit())))
    assert images.error is None and len(names(tmp_path)) == 2


# ----- Uncertain images -----


def test_uncertain_image_is_saved_once(tmp_path):
    images = TrainingImages({"enabled": True})
    for _ in range(2):
        images.save(config_for(tmp_path), reading(0.1, digit_1=("5", digit())))
    assert names(tmp_path) == ["digit_1_label=5"], "the collection has it already"


@pytest.mark.parametrize("enabled, saved", [(True, 1), (False, 3)])
def test_uncertain_images_without_the_collection(tmp_path, monkeypatch, enabled, saved):
    times = iter(range(100))
    monkeypatch.setattr(
        "watermeter.low_confidence_capture.datetime",
        SimpleNamespace(now=lambda: SimpleNamespace(strftime=lambda _: f"202601051200{next(times):02}")),
    )
    images = TrainingImages()
    for seed in range(3):
        images.save(config_for(tmp_path, dedup_enabled=enabled), reading(0.1, analog_1=("3.47", dial(3.47, seed))))
    assert len(names(tmp_path)) == saved


@pytest.mark.parametrize("scope, saved", [("input", 1), ("input+ground_truth", 0)])
def test_scope_of_uncertain_images(tmp_path, scope, saved):
    put(tmp_path, f"digits/ground_truth/5/digit_1_{TIME}.jpg", digit())
    TrainingImages().save(config_for(tmp_path, dedup_scope=scope), reading(0.1, digit_1=("5", digit())))
    assert len(list((tmp_path / "digits").glob("input/*.jpg"))) == saved


# ----- Slow disk -----


def test_slow_first_look_does_not_hold_up_readings(tmp_path, monkeypatch):
    """Until the stored images are known, nothing is collected. Uncertain images are saved."""
    release = threading.Event()
    listing = image_filter._images
    monkeypatch.setattr(image_filter, "_images", lambda folder: release.wait(20) and listing(folder))
    monkeypatch.setattr(training_images, "WAIT_FOR_STORED_S", 0.05)
    images = TrainingImages({"enabled": True})
    start = time.perf_counter()
    images.save(config_for(tmp_path), reading(digit_1=("5", digit())))
    assert time.perf_counter() - start < 1 and names(tmp_path) == [] and images.error is None
    images.save(config_for(tmp_path), reading(0.1, digit_2=("5", digit())))
    assert [n.split("_")[1] for n in names(tmp_path)] == ["2"]
    release.set()
    assert images._stored.complete(10)
    images.save(config_for(tmp_path), reading(digit_1=("5", digit())))
    assert len(names(tmp_path)) == 2


# ----- Free space -----


@pytest.fixture
def free(monkeypatch):
    usage = SimpleNamespace(total=100 * MIN_FREE_BYTES, free=MIN_FREE_BYTES)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage)
    return usage


def test_pause_without_space(tmp_path, free, caplog):
    images = TrainingImages({"enabled": True})
    messages = lambda: [r for r in caplog.records if "collection of training images" in r.getMessage()]  # noqa: E731
    with caplog.at_level(logging.INFO):
        images.save(config_for(tmp_path), reading(digit_1=("1", digit("1"))))
        assert images.paused is None and len(names(tmp_path)) == 1
        free.free -= 1
        for n in "234":
            images.save(config_for(tmp_path), reading(digit_1=(n, digit(n))))
        assert images.paused == "less than 2 GB is free" and images.error is None
        assert len(names(tmp_path)) == 1 and len(messages()) == 1
        images.save(config_for(tmp_path), reading(0.1, digit_1=("5", digit("5"))))
        assert len(names(tmp_path)) == 2, "uncertain images are saved"
        free.free += 1
        images.save(config_for(tmp_path), reading(digit_1=("6", digit("6"))))
        assert images.paused is None and len(names(tmp_path)) == 3 and len(messages()) == 2


def test_uncertain_images_alone_do_not_pause(tmp_path, free):
    free.free = 0
    images = TrainingImages()
    images.save(config_for(tmp_path), reading(0.1, digit_1=("5", digit())))
    assert images.paused is None and len(names(tmp_path)) == 1


def test_unknown_space(tmp_path, free, monkeypatch):
    free.total = free.free = 0
    assert not lacks_space(tmp_path / "not" / "yet")

    def fail(path):
        raise OSError("not supported")

    monkeypatch.setattr(shutil, "disk_usage", fail)
    assert not lacks_space(tmp_path)


def test_label_page_names_the_pause(test_client, mock_service, monkeypatch):
    templates = Jinja2Templates(directory=str(Path(pages.__file__).parents[1] / "templates"))
    pages.register_template_globals(templates)
    monkeypatch.setattr(pages, "templates", templates)
    mock_service.training_images = TrainingImages({"enabled": True})
    assert "collection is paused" not in test_client.get("/label").text
    mock_service.training_images.paused = "less than 2 GB is free"
    page = test_client.get("/label").text
    assert "The collection is paused: less than 2 GB is free" in page and "Images are not saved" not in page


def test_old_counters_are_left_alone(tmp_path, monkeypatch):
    counts = put(tmp_path, "collection_counts.json", b'{"digits": {"digit_1": {"5": 10}}}')
    before = counts.stat().st_mtime_ns
    TrainingImages({"enabled": True}).save(config_for(tmp_path / "training"), reading(digit_1=("5", digit())))
    assert counts.stat().st_mtime_ns == before and len(names(tmp_path)) == 1
