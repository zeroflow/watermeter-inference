"""Date and age of the reference image on the ROI page (age by the clock of the server)."""

import os
import time
from datetime import datetime

import pytest

from watermeter.routes import roi


@pytest.fixture
def reference(tmp_path, monkeypatch):
    path = tmp_path / "data" / "reference_raw.jpg"
    monkeypatch.setattr(roi, "REFERENCE_PATH", path)
    return path


class _Answer:
    headers = {"content-type": "image/jpeg"}
    content = b"\xff\xd8\xffnew"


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
