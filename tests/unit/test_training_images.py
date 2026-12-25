"""Saving training images: after the value, beside the event loop, and without any effect on the reading.

All meter values are invented.
"""

import asyncio
import errno
import json
import logging
import os
import threading
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

import watermeter.app as app_module
from tests.unit.reading_scenarios import dials, digits
from tests.unit.test_lost_value import cannot_be_denied
from tests.unit.test_published_value import run, usage
from watermeter import json_files, label_files
from watermeter.data_collector import DataCollector
from watermeter.label_files import save_image
from watermeter.low_confidence_capture import LowConfidenceCapture
from watermeter.training_images import TrainingImages

FULL = "No space left on device"
UNSURE = {"digit_3": 0.4, "analog_1": 0.3}
COLLECT = {"enabled": True, "quota_per_class": 100, "dedup_enabled": False}


def full_disk(path):
    return OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))


class Disk:
    """Files below ``folder`` are cut off while it is full. ``full`` can also be the name of one kind of image."""

    def __init__(self, monkeypatch, folder):
        self.folder, self.full = folder, False
        write_bytes, write_json, try_directory = Path.write_bytes, json_files.write_json, json_files.try_directory

        def cut_off(path, data):
            if self.is_full(path):
                write_bytes(path, data[: len(data) // 2])
                raise full_disk(path)
            return write_bytes(path, data)

        def refuse(function):
            def call(path, *args):
                if self.is_full(path):
                    raise full_disk(path)
                return function(path, *args)

            return call

        monkeypatch.setattr(Path, "write_bytes", cut_off)
        monkeypatch.setattr(json_files, "write_json", refuse(write_json))
        monkeypatch.setattr(json_files, "try_directory", refuse(try_directory))

    def is_full(self, path):
        if not path.is_relative_to(self.folder):
            return False
        return self.full is True or (bool(self.full) and self.full in path.parts)


@pytest.fixture
def training(tmp_path):
    return tmp_path / "training"


@pytest.fixture
def disk(monkeypatch, training):
    return Disk(monkeypatch, training)


def files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def sections(**low_confidence):
    values = {"save_enabled": True, "save_rate_limit": 0, "dedup_enabled": False, **low_confidence}
    return {"low_confidence": values, "homeassistant": {"enabled": True}}


async def read(b, value, **kwargs):
    await b.read(digits=digits(value), dials=dials(value), confidence=UNSURE, after=3600, **kwargs)


def messages(caplog):
    return [r.getMessage() for r in caplog.records if "raining images" in r.getMessage()]


# ----- One image -----


def test_an_image_is_saved_as_a_whole_or_not_at_all(training, disk):
    path = training / "digits" / "input" / "a.jpg"
    save_image(path, b"12345678")
    assert path.read_bytes() == b"12345678" and files(training) == ["digits/input/a.jpg"]
    disk.full = True
    with pytest.raises(OSError):
        save_image(path.with_name("b.jpg"), b"12345678")
    assert files(training) == ["digits/input/a.jpg"]


def test_the_helper_is_not_left_alone(training, monkeypatch):
    """The picture of the next dial is saved with the image, or not at all."""
    replace = os.replace

    def fail_for_the_image(source, target):
        if not target.stem.endswith("_next"):
            raise full_disk(target)
        replace(source, target)

    monkeypatch.setattr(label_files.os, "replace", fail_for_the_image)
    with pytest.raises(OSError):
        save_image(training / "analog_1.jpg", b"dial", b"next dial")
    assert files(training) == []
    monkeypatch.undo()
    save_image(training / "analog_1.jpg", b"dial", b"next dial")
    assert files(training) == ["analog_1.jpg", "analog_1_next.jpg"]


# ----- Whole readings -----


@pytest.mark.parametrize("collect", [False, True], ids=["low confidence", "collection"])
def test_a_full_disk_does_not_change_the_reading(tmp_path, monkeypatch, training, disk, caplog, collect):
    changes = sections(save_enabled=not collect)
    changes["inference"] = {"data_collection": {**COLLECT, "enabled": collect}}

    async def scenario(b):
        await b.start(12.34)
        await read(b, 12.35)
        saved = files(training)
        assert len([f for f in saved if not f.endswith("_next.jpg")]) == (7 if collect else 2)
        usual = b.service.current_state["warnings"]
        assert b.service.training_images.error is None

        disk.full = True
        caplog.clear()
        for value in (12.36, 12.37, 12.38):
            await read(b, value)
            state = b.service.current_state
            assert b.service.previous_value == usage(b) == value and state["status"] == "warning"
            assert [w.split(":")[0] for w in state["warnings"]] == [w.split(":")[0] for w in usual]
            assert state["health"]["problem"] is False
            assert b.service.training_images.error == FULL
        assert files(training) == saved, "nothing incomplete is left"
        assert len(messages(caplog)) == 1 and FULL in messages(caplog)[0]

        disk.full = False
        await read(b, 12.39)
        assert b.service.training_images.error is None
        assert len(messages(caplog)) == 2, "it says once that saving works again"
        await read(b, 12.40)
        assert len(messages(caplog)) == 2

    with caplog.at_level(logging.INFO, logger="watermeter.training_images"):
        run(tmp_path, monkeypatch, scenario, **changes)


def test_the_value_is_sent_before_the_images_are_saved(tmp_path, monkeypatch):
    seen = []

    async def scenario(b):
        await b.start(12.34)
        monkeypatch.setattr(TrainingImages, "save", lambda *args: seen.append((usage(b), threading.current_thread())))
        await read(b, 12.35)
        await read(b, 99.99)  # rejected
        assert b.service.previous_value == 12.35

    run(tmp_path, monkeypatch, scenario, **sections())
    assert [value for value, _ in seen] == [12.35, 12.35]
    assert all(thread is not threading.main_thread() for _, thread in seen)


def test_an_unexpected_error_does_not_end_the_reading(tmp_path, monkeypatch):
    def broken(*args):
        raise ValueError("boom")

    async def scenario(b):
        await b.start(12.34)
        monkeypatch.setattr(LowConfidenceCapture, "save", broken)
        await read(b, 12.35)
        assert b.service.previous_value == 12.35 and b.service.training_images.error == "boom"

    run(tmp_path, monkeypatch, scenario, **sections())


@cannot_be_denied
def test_read_only_directory(tmp_path, monkeypatch, training):
    training.mkdir()

    async def scenario(b):
        await b.start(12.34)
        training.chmod(0o500)
        try:
            await read(b, 12.35)
            assert b.service.previous_value == 12.35
            assert b.service.training_images.error == "Permission denied"
        finally:
            training.chmod(0o700)
        await read(b, 12.36)
        assert b.service.training_images.error is None and files(training)

    run(tmp_path, monkeypatch, scenario, **sections())


def test_collection_directory_that_cannot_be_created(tmp_path, monkeypatch, training):
    """The service starts, and the collection begins as soon as the directory can be created."""
    training.write_text("a file")
    changes = {**sections(save_enabled=False), "inference": {"data_collection": COLLECT}}

    async def scenario(b):
        await b.start(12.34)
        await read(b, 12.35)
        assert b.service.previous_value == 12.35 and b.service.training_images.error
        training.unlink()
        await read(b, 12.36)
        assert b.service.training_images.error is None and len(files(training)) == 7

    run(tmp_path, monkeypatch, scenario, **changes)


# ----- When does the error end? -----


def config_for(training, **low_confidence):
    values = {"save_enabled": True, "save_rate_limit": 0, "dedup_enabled": False, "save_path": str(training)}
    return {
        "images": {"process_separate": False},
        "detection": {"digits": {"rois": [{}]}, "analogs": {"rois": [{}, {}]}},
        "inference": {"confidence_threshold": 0.6},
        "low_confidence": {**values, **low_confidence},
    }


def unsure(*positions):
    kinds = {"digit": "digits", "analog": "arrows"}
    return {
        p: {"id": p, "class": "3", "confidence": 0.1, "model": kinds[p.split("_")[0]], "image_bytes": p.encode() * 9}
        for p in positions
    }


def test_the_error_ends_without_a_new_image(training, disk):
    images, config = TrainingImages(), config_for(training)
    disk.full = True
    images.save(config, unsure("digit_1"))
    images.save(config, {})
    assert images.error == FULL
    disk.full = False
    images.save(config, {})
    assert images.error is None


def test_digits_and_dials_can_be_different_disks(training, disk):
    images, config = TrainingImages(), config_for(training)
    disk.full = "digits"
    images.save(config, unsure("digit_1", "analog_1"))
    assert images.error == FULL
    images.save(config, unsure("analog_1"))
    assert images.error == FULL, "the dials are saved, the digits still are not"
    disk.full = False
    images.save(config, unsure("analog_1"))
    assert images.error is None


def test_another_directory_or_saving_switched_off_ends_the_error(training, disk, tmp_path):
    images = TrainingImages()
    for change in ({"save_path": str(tmp_path / "other")}, {"save_enabled": False}):
        disk.full = True
        images.save(config_for(training), unsure("digit_1"))
        assert images.error == FULL
        images.save(config_for(training, **change), {})
        assert images.error is None, change


def test_a_failed_image_is_not_rate_limited(training, disk):
    images, config = TrainingImages(), config_for(training, save_rate_limit=3600)
    disk.full = True
    images.save(config, unsure("digit_1"))
    disk.full = False
    images.save(config, unsure("digit_1"))
    assert len(files(training)) == 1
    images.save(config, unsure("digit_1"))
    assert len(files(training)) == 1


# ----- Counters of the collection -----


def test_counters_that_cannot_be_written(tmp_path, training, monkeypatch, caplog):
    """The images are saved, the quota holds in memory, and all counts are written later."""
    data = tmp_path / "data"
    disk = Disk(monkeypatch, data)
    disk.full = True
    collector = DataCollector({**COLLECT, "quota_per_class": 2}, str(training), str(data))
    results = [collector.collect("digits", "digit_1", "3", b"image %d" % i) for i in range(3)]
    assert results == [True, True, False] and len(files(training)) == 2
    assert len([r for r in caplog.records if "counters" in r.getMessage()]) == 1
    disk.full = False
    assert collector.collect("digits", "digit_1", "4", b"image")
    assert json.loads((data / "collection_counts.json").read_text())["digits"]["digit_1"] == {"3": 2, "4": 1}


# ----- Start and Home -----


def test_image_from_home_is_not_left_incomplete(test_client, mock_service, training, disk):
    mock_service.config["low_confidence"]["save_path"] = str(training)
    image = {"id": "analog_1", "model": "arrows", "image_base64": "MTIzNDU2Nzg=", "next_image_base64": "MTIzNDU2Nzg="}
    disk.full = True
    answer = test_client.post("/api/submit-training", json=image)
    assert answer.status_code == 500 and FULL in answer.json()["message"] and files(training) == []
    assert str(training) not in answer.json()["message"]
    disk.full = False
    assert test_client.post("/api/submit-training", json=image).status_code == 200
    assert len(files(training)) == 2


@pytest.mark.parametrize("kind", ["digits", "arrows"])
def test_images_that_cannot_be_listed_do_not_end_the_start(training, monkeypatch, caplog, kind):
    for name in ("digits", "arrows"):
        (training / name / "ground_truth").mkdir(parents=True)
    denied = training / kind / "ground_truth"
    iterdir = Path.iterdir

    def deny(path):
        if path == denied:
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return iterdir(path)

    monkeypatch.setattr(Path, "iterdir", deny)
    started = []
    service = MagicMock(process_reading=AsyncMock(), config={"low_confidence": {"save_path": str(training)}})
    monkeypatch.setattr(app_module, "get_service", lambda: service)
    monkeypatch.setattr(app_module, "_auth_startup", AsyncMock())

    async def start():
        async with app_module.lifespan(app_module.app):
            started.append(True)

    asyncio.run(start())
    assert started and any("Duplicate training images" in r.getMessage() for r in caplog.records)
