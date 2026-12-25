"""Prune previews and mislabel scan results are kept for a limited time and in a limited number."""

import shutil
import subprocess
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import watermeter.routes.models as models
from watermeter.temporary_results import MAX_AGE, TemporaryResults

ROOT = Path(__file__).resolve().parents[2]


class Clock:
    """A clock that only moves when a test says so."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(clock):
    return TemporaryResults(clock=clock)


def test_limit_is_30_minutes():
    assert MAX_AGE == 30 * 60


def test_result_expires(store, clock):
    store["digits"] = "a"
    clock.now += MAX_AGE - 1
    assert store["digits"] == "a"
    assert "digits" in store
    clock.now += 1
    assert "digits" not in store
    assert store.get("digits") is None
    assert store.pop("digits") is None
    with pytest.raises(KeyError):
        store["digits"]


def test_access_does_not_extend_the_time_but_a_new_result_does(store, clock):
    store["digits"] = "a"
    clock.now += MAX_AGE - 1
    store.get("digits")
    store["digits"] = "b"
    clock.now += MAX_AGE - 1
    assert store.get("digits") == "b"
    clock.now += 1
    assert store.get("digits") is None


def test_any_access_frees_all_expired_results(store, clock):
    store["digits"] = "a"
    clock.now += MAX_AGE
    store.get("other")
    assert not store._entries


def test_oldest_of_more_than_four_is_dropped(store, clock):
    for key in "abcd":
        store[key] = key
        clock.now += 1
    store["a"] = "new"  # now the youngest
    store["e"] = "e"
    assert [key for key in "abcde" if key in store] == ["a", "c", "d", "e"]


def test_parallel_access(clock):
    store = TemporaryResults(clock=clock)
    errors = []
    start = threading.Barrier(8)

    def work(n):
        try:
            start.wait(timeout=10)
            for i in range(500):
                store[f"{n}-{i % 6}"] = i
                clock.now += 1
                store.get(f"{(n + 1) % 8}-{i % 6}")
                store.pop(f"{n}-{i % 6}")
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors
    assert len(store._entries) <= 4


# --- the routes ---


@pytest.fixture
def training(test_client, mock_service, tmp_path, monkeypatch, clock):
    """Two identical images, a fixed clock, and a model that calls every image an 8."""
    mock_service.config = {"low_confidence": {"save_path": str(tmp_path / "training")}}
    monkeypatch.setattr(models, "_prune_previews", TemporaryResults(clock=clock))
    monkeypatch.setattr(models, "_mislabel_scans", TemporaryResults(clock=clock))
    image = tmp_path / "training" / "digits" / "ground_truth" / "3" / "a.jpg"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    return image


def _preview(image):
    return {"classes": {"3": {"candidates": [image.name]}}}


def test_expired_preview_deletes_nothing(test_client, training, clock):
    models._prune_previews["digits"] = _preview(training)
    clock.now += MAX_AGE
    resp = test_client.post("/api/training-data/prune/confirm", json={"type": "digits"})
    assert resp.status_code == 409
    assert "30 minutes" in resp.json()["message"]
    assert "preview again" in resp.json()["message"]
    assert training.exists()


def test_preview_is_usable_until_it_expires(test_client, training, clock):
    models._prune_previews["digits"] = _preview(training)
    clock.now += MAX_AGE - 1
    resp = test_client.post("/api/training-data/prune/confirm", json={"type": "digits"})
    assert (resp.status_code, resp.json()["total_deleted"]) == (200, 1)
    assert not training.exists()


def test_expired_scan_moves_nothing(test_client, training, clock, monkeypatch):
    classifier = MagicMock(classes=["3", "8"])
    classifier.predict.return_value = {"class": "8", "confidence": 0.7}
    service = MagicMock()
    service.get_classifier.return_value = classifier
    monkeypatch.setattr("watermeter.mislabel_detector.get_inference_service", lambda: service)

    resp = test_client.post("/api/training-data/mislabel/scan", json={"type": "digits"})
    assert resp.status_code == 200
    assert resp.json()["suspects"][0]["image_base64"]
    assert "image_base64" not in str(models._mislabel_scans["digits"])  # shown once, not kept in memory

    clock.now += MAX_AGE
    body = {"type": "digits", "selected": [str(training)]}
    resp = test_client.post("/api/training-data/mislabel/confirm", json=body)
    assert resp.status_code == 409
    assert "30 minutes" in resp.json()["message"]
    assert "scan again" in resp.json()["message"]
    assert training.exists()


def test_page_handles_an_expired_result():
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    result = subprocess.run(
        ["node", "tests/unit/js/expired_result_check.js"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "expired results: all checks passed" in result.stdout
