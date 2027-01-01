"""Routes for labelling by the calibration, and what refuses to run beside it."""

import asyncio
import time
from unittest.mock import MagicMock

import pytest

import watermeter.routes.archive_labels as routes
from tests.unit.test_archive_labels import MARKED, Meter
from watermeter import archive_labels, calibrated_arrows
from watermeter.archive_labels import ArchiveLabels
from watermeter.training_manager import JobStatus, TrainingManager

URL = "/api/training-data/calibrated"


@pytest.fixture
def setup(test_client, mock_service, tmp_path, monkeypatch):
    monkeypatch.setattr(calibrated_arrows, "CALIBRATION_DIR", tmp_path)
    meter = Meter(tmp_path)
    mock_service.config = {**meter.config, "low_confidence": {"save_path": str(meter.training)}}
    mock_service.processing_lock = asyncio.Lock()
    mock_service.calibration_session.progress = ""
    monkeypatch.setattr("watermeter.training_manager.get_model_manager", MagicMock())
    labels, manager = ArchiveLabels(), TrainingManager()
    monkeypatch.setattr(archive_labels, "_archive_labels", labels)
    monkeypatch.setattr(routes, "get_training_manager", lambda: manager)
    for module in ("training", "models"):
        monkeypatch.setattr(f"watermeter.routes.{module}.get_training_manager", lambda: manager)
    return test_client, meter, labels, manager, mock_service


def status(client):
    answer = client.get(f"{URL}/status")
    assert answer.status_code == 200
    return answer.json()


def test_run_status_and_delete(setup):
    client, meter, _, _, _ = setup
    before = status(client)
    assert before["stock"] == {
        "archived": 0, "earlier": 0, "images": 0, "outdated": 0, "problem": None, "calibrate": False,
    }
    assert client.post(f"{URL}/start").json()["message"] == "There are no archived images"
    meter.frame(3.4, 4.0)
    meter.put("5.0", MARKED)
    assert status(client)["stock"]["outdated"] == 1
    assert client.post(f"{URL}/start").status_code == 200
    until = time.monotonic() + 20
    while (state := status(client))["running"]:
        assert state["stock"] is None and time.monotonic() < until
        time.sleep(0.02)
    assert (state["done"], state["total"], state["result"]["added"], state["result"]["replaced"]) == (1, 1, 2, 1)
    assert (state["stock"]["images"], state["stock"]["outdated"]) == (2, 0)
    assert client.delete(URL).json() == {"success": True, "deleted": 2}
    assert client.post(f"{URL}/stop").status_code == 409


def test_not_calibrated(setup):
    client, meter, _, _, _ = setup
    (meter.root / "cal.json").unlink()
    stock = status(client)["stock"]
    assert stock["calibrate"] is True and "not calibrated" in stock["problem"]
    assert client.post(f"{URL}/start").status_code == 409


def test_refused_during_training_and_benchmark(setup):
    client, meter, labels, manager, _ = setup
    meter.frame(3.4, 4.0)
    image = meter.put("5.0", MARKED)
    states = [
        ("_training_slot_taken", True, False),
        ("_auto_benchmark_pending", [("arrows", "m")], []),
        ("active_benchmark_job", type("Job", (), {"status": JobStatus.RUNNING})(), None),
    ]
    for name, busy, idle in states:
        setattr(manager, name, busy)
        for answer in (client.post(f"{URL}/start"), client.delete(URL)):
            assert answer.status_code == 409 and "training or benchmark" in answer.json()["message"]
        setattr(manager, name, idle)
    assert image.exists() and not labels.active and not manager.busy


def test_refused_during_calibration(setup):
    client, meter, labels, _, service = setup
    meter.frame(3.4, 4.0)
    service.calibration_session.progress = "running"
    answer = client.post(f"{URL}/start")
    assert answer.status_code == 409 and "calibrated" in answer.json()["message"] and not labels.active


@pytest.mark.parametrize(
    "method, path, body",
    [
        (
            "POST",
            "/api/training/start",
            {"model_type": "digits", "architecture": "resnet18", "resolution": 128, "seeds": [1]},
        ),
        ("POST", "/api/models/arrows/some_model/benchmark", None),
        ("POST", "/api/models/benchmark-all", None),
        ("POST", "/api/arrows/calibrate", None),
        ("POST", "/api/calibration/run", None),
        ("DELETE", "/api/calibration/pivot/analog_1", None),
        ("POST", f"{URL}/start", None),
        ("DELETE", URL, None),
    ],
)
def test_others_are_refused_while_labelling(setup, method, path, body):
    client, _, labels, manager, service = setup
    labels.reserve("run")
    answer = client.request(method, path, json=body)
    assert answer.status_code == 409 and "being labelled" in answer.json()["message"]
    assert manager.active_training_job is None and manager.active_benchmark_job is None
    service.calibration_session.run.assert_not_called()
    service.calibration_session.clear_pivot_override.assert_not_called()


def test_large_archive_does_not_hold_up_the_status(setup):
    client, meter, _, _, _ = setup
    folder = meter.root / "archive" / "2026-01-02"
    folder.mkdir(parents=True)
    for i in range(20_000):
        (folder / f"{i:06d}_000000.jpg").touch()
    started = time.monotonic()
    state = status(client)
    assert state["stock"]["archived"] == 20_000 and state["limit"] == 2000
    assert time.monotonic() - started < 2
