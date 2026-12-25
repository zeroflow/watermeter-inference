"""Undo, skip and collision-safe names of the label routes (design D9)."""

import asyncio
import json
import os
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

from tests.unit.test_job_guard import async_client
from watermeter import image_hash, label_files
from watermeter.data_collector import DataCollector
from watermeter.low_confidence_capture import LowConfidenceCapture
from watermeter.training_core import RegressionArrowDataset
from watermeter.training_manager import TrainingManager
from watermeter.watermeter_service import WatermeterService

DIAL, HELPER = "analog_1_20260105.jpg", "analog_1_20260105_next.jpg"


@pytest.fixture
def root(tmp_path, mock_service):
    root = tmp_path / "training"
    mock_service.config["low_confidence"] = {"save_path": str(root)}
    for model_type in ("digits", "arrows"):
        (root / model_type / "input").mkdir(parents=True)
    return root


def put(root, path, content=None):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content if content is not None else path.encode())
    return file


def files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def submit(client, name=DIAL, label="3.7", model_type="arrows"):
    return client.post("/api/label/submit", json={"filename": name, "model_type": model_type, "label": label})


def delete(client, name=DIAL, model_type="arrows"):
    return client.post("/api/label/delete", json={"filename": name, "model_type": model_type})


def undo(client, step):
    return client.post("/api/label/undo", json=step)


def next_image(client, **params):
    return client.get("/api/label/next-image", params=params)


# ----- Undo -----


@pytest.mark.parametrize("action, label", [(submit, "3.7"), (delete, None)])
def test_undo_restores_image_and_helper(test_client, root, action, label):
    put(root, f"arrows/input/{DIAL}", b"dial")
    put(root, f"arrows/input/{HELPER}", b"helper")
    before = files(root)

    answer = action(test_client).json()
    step = answer["undo"]
    assert (step["type"], step["name"], step["label"]) == ("arrows", DIAL, label)
    where = f"arrows/ground_truth/3.7/{DIAL}" if label else f"arrows/undo/{DIAL}"
    assert files(root) == {where: b"dial", f"arrows/undo/{HELPER}": b"helper"}

    restored = undo(test_client, step)
    assert restored.status_code == 200
    assert restored.json()["filename"] == DIAL and restored.json()["model_type"] == "arrows"
    assert files(root) == before
    assert not (root / "arrows/ground_truth/3.7").exists(), "training on classes fails on an empty one"
    assert next_image(test_client, filename=DIAL).json()["next_image_base64"]


def test_undo_twice_is_refused(test_client, root):
    put(root, f"arrows/input/{DIAL}")
    step = submit(test_client).json()["undo"]
    assert undo(test_client, step).status_code == 200
    before = files(root)
    answer = undo(test_client, step)
    assert answer.status_code == 409 and answer.json()["success"] is False and answer.json()["message"]
    assert files(root) == before


def test_only_the_last_step_can_be_undone(test_client, root):
    put(root, "digits/input/a.jpg")
    put(root, f"arrows/input/{DIAL}")
    put(root, f"arrows/input/{HELPER}")
    put(root, "digits/input/b.jpg")
    first = delete(test_client, "a.jpg", "digits").json()["undo"]
    second = submit(test_client).json()["undo"]
    assert not (root / "digits/undo/a.jpg").exists(), "the older step is final, also for the other type"
    third = submit(test_client, "b.jpg", "4", "digits").json()["undo"]
    assert undo(test_client, first).status_code == 409
    assert undo(test_client, second).status_code == 409, "its helper image is gone"
    assert undo(test_client, third).status_code == 200


def test_failed_step_keeps_the_previous_undo(test_client, root):
    put(root, "digits/input/a.jpg")
    step = delete(test_client, "a.jpg", "digits").json()["undo"]
    assert delete(test_client, "missing.jpg", "digits").status_code == 404
    assert undo(test_client, step).status_code == 200


@pytest.mark.parametrize("change", ["changed", "removed", "target exists", "helper target exists", "helper changed"])
def test_undo_of_something_changed_moves_nothing(test_client, root, change):
    put(root, f"arrows/input/{DIAL}", b"dial")
    put(root, f"arrows/input/{HELPER}", b"helper")
    step = submit(test_client).json()["undo"]
    if change == "changed":
        put(root, f"arrows/ground_truth/3.7/{DIAL}", b"another image")
    elif change == "removed":
        (root / f"arrows/ground_truth/3.7/{DIAL}").unlink()
    elif change == "helper changed":
        put(root, f"arrows/undo/{HELPER}", b"another helper")
    else:
        put(root, f"arrows/input/{DIAL if change == 'target exists' else HELPER}", b"new image")
    before = files(root)
    answer = undo(test_client, step)
    assert answer.status_code == 409 and answer.json()["message"]
    assert files(root) == before


def test_undo_after_a_restart(test_client, root):
    """The answer is all that is needed: no state in the process."""
    put(root, f"arrows/input/{DIAL}")
    step = json.loads(json.dumps(delete(test_client).json()["undo"]))
    label_files._lock = threading.Lock()
    assert undo(test_client, step).status_code == 200


# ----- Names -----


def test_label_does_not_overwrite(test_client, root):
    for number, name in enumerate([None, "a_1.jpg", "a_2.jpg"]):
        put(root, "digits/input/a.jpg", b"new %d" % number)
        answer = submit(test_client, "a.jpg", "5", "digits").json()
        assert answer["undo"]["stored"] == (name or "a.jpg")
    assert files(root / "digits/ground_truth/5") == {"a.jpg": b"new 0", "a_1.jpg": b"new 1", "a_2.jpg": b"new 2"}
    assert undo(test_client, answer["undo"]).status_code == 200
    assert files(root) == {
        "digits/ground_truth/5/a.jpg": b"new 0",
        "digits/ground_truth/5/a_1.jpg": b"new 1",
        "digits/input/a.jpg": b"new 2",
    }


def test_second_deletion_of_the_same_name(test_client, root):
    put(root, "digits/input/a.jpg", b"first")
    delete(test_client, "a.jpg", "digits")
    put(root, "digits/input/a.jpg", b"second")
    step = delete(test_client, "a.jpg", "digits").json()["undo"]
    assert list(files(root).values()) == [b"second"]
    assert undo(test_client, step).status_code == 200
    assert files(root) == {"digits/input/a.jpg": b"second"}


def test_file_written_at_the_last_moment_is_not_overwritten(test_client, root, monkeypatch):
    """Another writer creates the target after every check, right before the move."""
    put(root, "digits/input/a.jpg", b"mine")
    original = label_files._reserve

    def reserve(path):
        if path.name == "a.jpg" and not path.exists():
            put(root, "digits/ground_truth/5/a.jpg", b"from an upload")
        return original(path)

    monkeypatch.setattr(label_files, "_reserve", reserve)
    submit(test_client, "a.jpg", "5", "digits")
    assert files(root) == {
        "digits/ground_truth/5/a.jpg": b"from an upload",
        "digits/ground_truth/5/a_1.jpg": b"mine",
    }


def slow_down(monkeypatch):
    """Overlapping steps all pass their checks before the first one moves a file, unless they wait for each other."""
    original = label_files._digest

    def digest(*args):
        result = original(*args)
        time.sleep(0.03)
        return result

    monkeypatch.setattr(label_files, "_digest", digest)


def run_together(test_client, *requests):
    async def scenario():
        async with async_client(test_client) as client:
            return await asyncio.gather(*(client.post(url, json=body) for url, body in requests))

    return asyncio.run(scenario())


def test_two_requests_for_the_same_image(test_client, root, monkeypatch):
    slow_down(monkeypatch)
    put(root, f"arrows/input/{DIAL}", b"dial")
    put(root, f"arrows/input/{HELPER}", b"helper")
    bodies = [("/api/label/submit", {"filename": DIAL, "model_type": "arrows", "label": f"{i}.0"}) for i in range(6)]
    answers = run_together(test_client, *bodies)
    assert sorted(a.status_code for a in answers) == [200] + [404] * 5
    assert sorted(files(root).values()) == [b"dial", b"helper"]
    winner = next(a for a in answers if a.status_code == 200)
    assert undo(test_client, winner.json()["undo"]).status_code == 200


def test_two_undos_at_the_same_time(test_client, root):
    put(root, f"arrows/input/{DIAL}")
    step = delete(test_client).json()["undo"]
    answers = run_together(test_client, *[("/api/label/undo", step)] * 4)
    assert sorted(a.status_code for a in answers) == [200, 409, 409, 409]


# ----- A move that fails half way -----


def failing_move(monkeypatch, number):
    """The move with this number fails like a full or read-only disk; its message holds a path."""
    original, calls = os.replace, []

    def replace(source, target):
        calls.append(source)
        if len(calls) == number:
            raise PermissionError(13, "Permission denied", str(source))
        return original(source, target)

    monkeypatch.setattr(label_files.os, "replace", replace)
    return calls


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("action", [submit, delete])
def test_step_that_fails_half_way_is_taken_back(test_client, root, monkeypatch, action, number):
    put(root, f"arrows/input/{DIAL}", b"dial")
    put(root, f"arrows/input/{HELPER}", b"helper")
    put(root, "digits/input/a.jpg")
    previous = delete(test_client, "a.jpg", "digits").json()["undo"]
    before = files(root)
    with monkeypatch.context() as patches:
        failing_move(patches, number)
        answer = action(test_client)
    assert answer.status_code == 500 and answer.json()["success"] is False
    assert str(root) not in answer.text and "training" not in answer.text
    assert files(root) == before
    assert undo(test_client, previous).status_code == 200


@pytest.mark.parametrize("number", [1, 2])
def test_undo_that_fails_half_way_is_taken_back(test_client, root, monkeypatch, number):
    put(root, f"arrows/input/{DIAL}", b"dial")
    put(root, f"arrows/input/{HELPER}", b"helper")
    step = submit(test_client).json()["undo"]
    before = files(root)
    with monkeypatch.context() as patches:
        failing_move(patches, number)
        answer = undo(test_client, step)
    assert answer.status_code == 500 and str(root) not in answer.text
    assert files(root) == before
    assert undo(test_client, step).status_code == 200, "it can be tried again"


def test_move_to_another_file_system(test_client, root, monkeypatch):
    """input and ground_truth can be separate mounts."""

    def replace(source, target):
        raise OSError(18, "Invalid cross-device link")

    put(root, f"arrows/input/{DIAL}", b"dial")
    put(root, f"arrows/input/{HELPER}", b"helper")
    before = files(root)
    monkeypatch.setattr(label_files.os, "replace", replace)
    step = submit(test_client).json()["undo"]
    assert files(root) == {f"arrows/ground_truth/3.7/{DIAL}": b"dial", f"arrows/undo/{HELPER}": b"helper"}
    assert undo(test_client, step).status_code == 200
    assert files(root) == before


# ----- Paths -----

BAD_NAMES = [
    "../../secret.jpg",
    "../ground_truth/5/a.jpg",
    "/etc/a.jpg",
    "sub/a.jpg",
    "..",
    "",
    ".jpg",
    "a.png",
    "a\0.jpg",
]
BAD_NAMES += ["..\\a.jpg", ".hashes.json"]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_bad_file_names(test_client, root, name):
    put(root, "secret.jpg")
    put(root, "digits/ground_truth/5/a.jpg")
    put(root, "digits/input/.hashes.json", b"{}")
    put(root, "digits/input/a.png")
    put(root, "digits/input/sub/a.jpg")
    before = files(root)
    for answer in (
        submit(test_client, name, "5", "digits"),
        delete(test_client, name, "digits"),
        next_image(test_client, filename=name, model_type="digits"),
    ):
        assert answer.status_code in (400, 404) and answer.json()["success"] is False
        assert str(root) not in answer.text
    assert files(root) == before


@pytest.mark.parametrize(
    "change",
    [
        *({"name": n} for n in BAD_NAMES),
        *({"stored": n} for n in BAD_NAMES),
        *({"helper": n} for n in BAD_NAMES),
        {"label": ".."},
        {"label": "../../digits/input"},
        {"label": "/etc"},
        {"label": ""},
        {"label": "11"},
        {"type": "../digits"},
        {"type": "other"},
        {"type": ""},
    ],
)
def test_forged_undo(test_client, root, change):
    put(root, "secret.jpg", b"dial")
    put(root, f"arrows/input/{DIAL}", b"dial")
    put(root, f"arrows/input/{HELPER}", b"helper")
    step = submit(test_client).json()["undo"]
    before = files(root)
    answer = undo(test_client, {**step, **change})
    assert answer.status_code in (400, 409, 422), answer.text
    assert str(root) not in answer.text
    assert files(root) == before


def test_link_out_of_the_folder_is_not_followed(test_client, root, tmp_path):
    outside = put(tmp_path, "outside.jpg", b"private")
    (root / "digits/input/link.jpg").symlink_to(outside)
    assert submit(test_client, "link.jpg", "5", "digits").status_code in (400, 404)
    assert next_image(test_client, filename="link.jpg").status_code in (400, 404)
    assert outside.read_bytes() == b"private"


def test_link_to_another_image_does_not_move_that_image(test_client, root):
    put(root, "digits/ground_truth/5/kept.jpg", b"kept")
    (root / "digits/input/link.jpg").symlink_to(root / "digits/ground_truth/5/kept.jpg")
    assert delete(test_client, "link.jpg", "digits").status_code == 400
    assert (root / "digits/ground_truth/5/kept.jpg").read_bytes() == b"kept"


# ----- Next image and skip -----


def test_skipped_images_come_last(test_client, root):
    for name in ("a", "b"):
        put(root, f"digits/input/{name}.jpg")
    put(root, "arrows/input/c.jpg")
    for _ in range(10):
        assert next_image(test_client, exclude=["a.jpg"]).json()["filename"] == "b.jpg"
    answer = next_image(test_client, exclude=["a.jpg", "b.jpg"]).json()
    assert answer["filename"] == "c.jpg", "a skipped digit comes after the dials"
    assert answer["remaining"] == {"digits": 2, "arrows": 1, "total": 3}, "skipped images still count"


@pytest.mark.parametrize("order", [["a.jpg", "b.jpg"], ["b.jpg", "a.jpg"], ["gone.jpg", "b.jpg", "a.jpg"]])
def test_only_skipped_images_left(test_client, root, order):
    for name in ("a", "b"):
        put(root, f"digits/input/{name}.jpg")
    first = next(name for name in order if name != "gone.jpg")
    assert next_image(test_client, exclude=order).json()["filename"] == first


def test_only_the_last_fifty_skips_count(test_client, root):
    put(root, "digits/input/old.jpg")
    put(root, "digits/input/new.jpg")

    def seen(others):
        skipped = ["old.jpg", *(f"x{i}.jpg" for i in range(others))]
        return {next_image(test_client, exclude=skipped).json()["filename"] for _ in range(40)}

    assert seen(49) == {"new.jpg"}
    assert seen(50) == {"new.jpg", "old.jpg"}


def test_requested_image(test_client, root):
    put(root, "digits/input/a.jpg")
    put(root, "arrows/input/a.jpg", b"dial")
    put(root, "arrows/input/b.jpg")
    assert next_image(test_client, filename="b.jpg", exclude=["b.jpg"]).json()["filename"] == "b.jpg"
    assert next_image(test_client, filename="a.jpg", model_type="arrows").json()["model_type"] == "arrows"
    gone = next_image(test_client, filename="gone.jpg")
    assert gone.status_code == 404 and gone.json()["success"] is False


def test_nothing_left(test_client, root):
    assert next_image(test_client, exclude=["a.jpg"]).json() == {
        "has_images": False,
        "message": "No unlabeled images available",
    }


# ----- The current page keeps working -----


def test_existing_answers_only_gain_the_undo_object(test_client, root):
    put(root, "digits/input/a_label=5.jpg", b"img")
    assert next_image(test_client).json() == {
        "has_images": True,
        "filename": "a_label=5.jpg",
        "model_type": "digits",
        "image_base64": "aW1n",
        "label_hint": "5",
        "remaining": {"digits": 1, "arrows": 0, "total": 1},
    }
    labelled = submit(test_client, "a_label=5.jpg", "5", "digits").json()
    assert labelled.pop("undo") and labelled == {"success": True, "message": "Image labeled as 5", "label": "5"}
    missing = submit(test_client, "a_label=5.jpg", "5", "digits")
    assert missing.status_code == 404
    assert missing.json() == {"success": False, "message": "Image not found: a_label=5.jpg"}
    put(root, "digits/input/b.jpg")
    deleted = delete(test_client, "b.jpg", "digits").json()
    assert deleted.pop("undo") and deleted == {"success": True, "message": "Image deleted: b.jpg"}


def test_counts_are_published_after_label_and_undo(test_client, root, mock_service):
    put(root, "digits/input/a.jpg")
    step = submit(test_client, "a.jpg", "5", "digits").json()["undo"]
    assert mock_service.publish_training_stats.call_count == 1
    undo(test_client, step)
    assert mock_service.publish_training_stats.call_count == 2


def test_file_work_does_not_run_on_the_event_loop(test_client, root, monkeypatch):
    threads = {}
    for name in ("next_image", "label_image", "delete_image", "undo"):
        original = getattr(label_files, name)

        def spy(*args, _name=name, _original=original, **kwargs):
            threads[_name] = threading.current_thread()
            return _original(*args, **kwargs)

        monkeypatch.setattr(label_files, name, spy)

    async def scenario():
        put(root, "digits/input/a.jpg")
        put(root, "digits/input/b.jpg")
        async with async_client(test_client) as client:
            await client.get("/api/label/next-image")
            body = {"filename": "a.jpg", "model_type": "digits", "label": "5"}
            step = (await client.post("/api/label/submit", json=body)).json()["undo"]
            await client.post("/api/label/undo", json=step)
            await client.post("/api/label/delete", json={"filename": "b.jpg", "model_type": "digits"})
        return threading.current_thread()

    loop_thread = asyncio.run(scenario())
    assert len(threads) == 4 and loop_thread not in threads.values()


# ----- Nothing else looks into undo/ -----


def jpeg(seed):
    pixels = np.random.default_rng(seed).integers(0, 255, (16, 16, 3), dtype=np.uint8)
    return cv2.imencode(".jpg", cv2.resize(pixels, (64, 64)))[1].tobytes()


@pytest.fixture
def with_undo(test_client, root):
    """One labelled and one waiting image per type; the undo folders hold other ones."""
    for model_type, label in (("digits", "5"), ("arrows", "3.7")):
        put(root, f"{model_type}/ground_truth/{label}/kept.jpg", jpeg(1))
        put(root, f"{model_type}/input/waiting.jpg", jpeg(2))
        put(root, f"{model_type}/undo/undone.jpg", jpeg(3))
        put(root, f"{model_type}/undo/undone_next.jpg", jpeg(4))
    return root


def test_statistics_ignore_undo(test_client, with_undo):
    stats = test_client.get("/api/training-data/stats").json()
    assert stats["ground_truth"] == {"digits": {"5": 1}, "arrows": {"3.7": 1}}
    assert stats["unlabeled"] == {"digits": 1, "arrows": 1}

    service = object.__new__(WatermeterService)
    service.config = {"homeassistant": {"publish_topic": "w"}, "low_confidence": {"save_path": str(with_undo)}}
    service._state = MagicMock(ha_publish_enabled=True)
    service._mqtt = MagicMock()
    service.publish_training_stats()
    sent = json.loads(service._mqtt.mqtt_client.publish.call_args.args[1])
    assert set(sent.values()) == {1}


def test_duplicate_checks_ignore_undo(with_undo):
    """The image in undo/ must neither be deleted nor keep an equal new image from being saved."""
    for model_type in ("digits", "arrows"):
        gt_dirs = [d for d in (with_undo / model_type / "ground_truth").iterdir()]
        assert image_hash.purge_duplicates(with_undo / model_type / "input", 0, gt_dirs)["removed"] == 0
        assert (with_undo / model_type / "undo/undone.jpg").exists()

    config = {"save_enabled": True, "save_rate_limit": 0, "save_path": str(with_undo), "dedup_threshold": 0}
    capture = LowConfidenceCapture({"low_confidence": config})
    asyncio.run(capture.save_low_confidence("digit_1", jpeg(3), {"model": "digits"}))
    assert len(list((with_undo / "digits/input").glob("digit_1_*.jpg"))) == 1

    collect = {"enabled": True, "quota_per_class": 5, "dedup_enabled": True, "dedup_threshold": 0}
    collector = DataCollector(collect, str(with_undo), str(with_undo.parent / "data"))
    assert collector.get_counts() == {}
    assert collector.collect("arrows", "analog_1", "3.7", jpeg(3))


def test_training_ignores_undo(with_undo, tmp_path):
    samples = RegressionArrowDataset(with_undo / "arrows/ground_truth").samples
    assert [Path(p).name for p, _ in samples] == ["kept.jpg"]
    manager = TrainingManager.__new__(TrainingManager)
    manager._create_arrow_dataset(with_undo / "arrows/ground_truth", tmp_path / "dataset", 0.1, MagicMock())
    assert [p.name for p in (tmp_path / "dataset").rglob("*.jpg")] == ["3.7_kept.jpg"]
    collected = manager._collect_benchmark_images(with_undo / "digits/ground_truth", "digits")
    assert {k: [p.name for p in v] for k, v in collected.items()} == {"5": ["kept.jpg"]}
