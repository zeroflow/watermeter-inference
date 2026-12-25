"""Reference image of the ROI page: only a complete image replaces it; date and age by the clock of the server."""

import errno
import os
import stat
import time
from datetime import datetime
from pathlib import Path

import pytest

from watermeter.routes import roi

SNAPSHOT = (Path(__file__).parents[1] / "fixtures" / "meter_snapshot.jpg").read_bytes()
CAMERA = "http://cam.example/a.jpg"


@pytest.fixture
def reference(tmp_path, monkeypatch):
    path = tmp_path / "data" / "reference_raw.jpg"
    monkeypatch.setattr(roi, "REFERENCE_PATH", path)
    return path


class _Answer:
    headers = {"content-type": "image/jpeg"}
    content = SNAPSHOT


async def _fetch(url, timeout):
    return _Answer()


def _write_old(path, seconds):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"old")
    taken = time.time() - seconds
    os.utime(path, (taken, taken))
    return taken


def test_age_of_an_existing_image(test_client, reference):
    taken = _write_old(reference, 3 * 86400 + 4 * 3600)
    info = test_client.get("/api/roi/config").json()["reference_image"]
    when = datetime.fromisoformat(info["taken_at"])
    assert when.tzinfo is not None
    assert when.timestamp() == int(taken)
    assert info["age"] == "3 d 4 h"
    assert 0 <= info["age_seconds"] - (3 * 86400 + 4 * 3600) < 60


def test_no_age_without_an_image(test_client, reference):
    assert test_client.get("/api/roi/config").json()["reference_image"] is None


def test_an_image_from_the_future_is_not_older_than_now(test_client, reference):
    _write_old(reference, -500)
    assert test_client.get("/api/roi/config").json()["reference_image"]["age_seconds"] == 0


def test_reload_image_answers_with_the_new_age(test_client, mock_service, reference, monkeypatch):
    _write_old(reference, 86400)
    mock_service.config["images"]["src"] = "http://cam.example/a.jpg"
    monkeypatch.setattr(roi, "fetch", _fetch)
    answer = test_client.post("/api/roi/fetch-image").json()
    assert answer["success"] is True
    assert answer["reference_image"]["age_seconds"] < 60
    assert reference.read_bytes() == _Answer.content
    assert test_client.get("/api/roi/config").json()["reference_image"]["age_seconds"] < 60


def test_a_failed_reload_keeps_image_and_age(test_client, mock_service, reference, monkeypatch):
    async def refuse(url, timeout):
        raise OSError("no route")

    _write_old(reference, 86400)
    mock_service.config["images"]["src"] = "http://cam.example/a.jpg"
    monkeypatch.setattr(roi, "fetch", refuse)
    answer = test_client.post("/api/roi/fetch-image").json()
    assert answer["success"] is False
    assert reference.read_bytes() == b"old"
    assert test_client.get("/api/roi/config").json()["reference_image"]["age"] == "1 d"


@pytest.fixture(params=["reload", "camera step"])
def fetch_new(request, test_client, mock_service, reference, monkeypatch):
    """Fetches a new reference image by one of the two routes; the camera answers with the given bytes."""
    mock_service.config["images"]["src"] = CAMERA

    def run(content, content_type="image/jpeg"):
        async def fetch(url, timeout):
            answer = _Answer()
            answer.content, answer.headers = content, {"content-type": content_type}
            return answer

        monkeypatch.setattr(roi, "fetch", fetch)
        if request.param == "reload":
            return test_client.post("/api/roi/fetch-image")
        return test_client.post("/api/roi/image-source", json={"url": CAMERA})

    return run


@pytest.mark.parametrize("exists", [True, False])
@pytest.mark.parametrize(
    "content, content_type",
    [
        (b"<html>Not found</html>", "text/html"),
        (b"<html>Not found</html>", "image/jpeg"),
        (SNAPSHOT[: len(SNAPSHOT) // 2], "image/jpeg"),
        (SNAPSHOT[:-100], "image/jpeg"),
        (b"", "image/jpeg"),
    ],
    ids=["text", "text sent as image", "half", "end missing", "empty"],
)
def test_only_a_complete_image_is_stored(fetch_new, reference, content, content_type, exists):
    if exists:
        _write_old(reference, 86400)
    answer = fetch_new(content, content_type).json()
    assert answer["success"] is False
    assert "did not send a complete image" in answer["message"]
    assert (reference.read_bytes() if exists else reference.exists()) == (b"old" if exists else False)


def test_a_complete_image_is_stored(fetch_new, reference):
    _write_old(reference, 86400)
    answer = fetch_new(SNAPSHOT, "application/octet-stream").json()
    assert answer["success"] is True
    assert reference.read_bytes() == SNAPSHOT
    assert [p.name for p in reference.parent.iterdir() if "reference" in p.name or "tmp" in p.name] == [reference.name]
    assert stat.S_IMODE(reference.stat().st_mode) == 0o644  # readable for a backup by another user


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_the_old_image_stays_when_the_disk_is_full(fetch_new, reference, monkeypatch, step):
    def full(*args):
        raise OSError(errno.ENOSPC, "No space left on device", str(reference))

    _write_old(reference, 86400)
    monkeypatch.setattr(roi.os, step, full)
    response = fetch_new(SNAPSHOT)
    monkeypatch.undo()
    assert response.status_code == 500
    assert "could not be stored: No space left on device" in response.json()["message"]
    assert reference.read_bytes() == b"old"
    assert not list(reference.parent.glob("*.tmp"))
