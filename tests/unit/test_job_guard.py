"""Limits on heavy actions: job guard, training queue limit, mislabel scan off the event loop."""

import asyncio
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import openvino
import pytest

import watermeter.routes.models as models_routes
import watermeter.routes.service as service_routes
import watermeter.routes.synthetic as synthetic_routes
import watermeter.routes.training as training_routes
from watermeter import inference, job_guard, training_manager
from watermeter.app import app
from watermeter.job_guard import MANUAL_READING, MISLABEL_SCAN, JobGuard, JobRefused
from watermeter.scheduling import SchedulingManager
from watermeter.training_manager import MAX_QUEUED_TRAININGS, JobStatus, TrainingManager, TrainingQueueFull

SCAN_URL = "/api/training-data/mislabel/scan"
GENERATE = {"type": "digits", "count_per_class": 1, "seed": 1}
TRAINING = {"model_type": "digits", "architecture": "resnet18", "resolution": 64, "seeds": [1]}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    """Process-wide guard on a clock the test controls."""
    clock = Clock()
    monkeypatch.setattr(job_guard, "_job_guard", JobGuard(clock=clock))
    return clock


def async_client(test_client):
    """The logged-in test client as an async one, for requests that overlap on one event loop."""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers=test_client.headers,
        cookies=test_client.cookies,
    )


# ----- JobGuard -----


def test_cooldown_counts_from_the_accepted_start():
    """A refused attempt gives the remaining time and does not extend it."""
    clock = Clock()
    guard = JobGuard(clock=clock)
    guard.start(MANUAL_READING, "busy")
    clock.now += 1.5
    with pytest.raises(JobRefused) as refused:
        guard.start(MANUAL_READING, "busy")
    assert refused.value.status_code == 429
    assert refused.value.headers == {"Retry-After": "4"}
    clock.now += 3.5
    guard.start(MANUAL_READING, "busy")


def test_other_actions_wait_ten_seconds_and_are_independent():
    clock = Clock()
    guard = JobGuard(clock=clock)
    guard.start(MANUAL_READING, "busy")
    guard.start(MISLABEL_SCAN, "busy")
    clock.now += 9
    guard.start(MANUAL_READING, "busy")
    with pytest.raises(JobRefused) as refused:
        guard.start(MISLABEL_SCAN, "busy")
    assert refused.value.headers == {"Retry-After": "1"}


def test_running_wins_over_cooldown_and_ends_with_an_exception():
    """409 while the block runs; a failing run does not leave the action locked."""
    clock = Clock()
    guard = JobGuard(clock=clock)
    with pytest.raises(ValueError):
        with guard.run(MISLABEL_SCAN, "scan runs"):
            with pytest.raises(JobRefused, match="scan runs") as refused:
                guard.start(MISLABEL_SCAN, "scan runs")
            assert refused.value.status_code == 409
            assert refused.value.headers == {}
            raise ValueError
    clock.now += 10
    guard.start(MISLABEL_SCAN, "scan runs")


# ----- Manual reading -----


def test_trigger_refusals(test_client, mock_service, clock):
    """429 with Retry-After right after a start, 409 during a reading, accepted after the cool-down."""
    mock_service.process_reading = AsyncMock()
    assert test_client.post("/api/trigger").status_code == 200

    again = test_client.post("/api/trigger")
    assert again.status_code == 429
    assert again.headers["Retry-After"] == "5"
    assert "try again in 5 s" in again.text

    mock_service.current_state["processing"] = True
    busy = test_client.post("/api/trigger")
    assert busy.status_code == 409
    assert "A reading is already running" in busy.text

    mock_service.current_state["processing"] = False
    clock.now += 5
    assert test_client.post("/api/trigger").status_code == 200
    assert mock_service.process_reading.call_count == 2


def test_trigger_without_models_does_not_start_the_cooldown(test_client, mock_service, monkeypatch):
    mock_service.process_reading = AsyncMock()
    monkeypatch.setattr(service_routes, "get_inference_service", lambda: SimpleNamespace(models_loaded=False))
    assert test_client.post("/api/trigger").status_code == 503
    monkeypatch.setattr(service_routes, "get_inference_service", lambda: SimpleNamespace(models_loaded=True))
    assert test_client.post("/api/trigger").status_code == 200


def test_cyclic_readings_ignore_the_cooldown(test_client, mock_service, clock):
    """A client in a tight loop is refused with 429 while the cyclic loop keeps reading."""
    mock_service.process_reading = AsyncMock()
    cyclic_reading = AsyncMock()

    async def scenario():
        scheduler = SchedulingManager(cyclic_interval=0.02, process_fn=cyclic_reading, stats_fn=MagicMock())
        scheduler.start_cyclic_loop()
        codes = []
        async with async_client(test_client) as client:
            while cyclic_reading.call_count < 5:
                codes.append((await client.post("/api/trigger")).status_code)
                await asyncio.sleep(0.001)  # the in-memory transport never waits, a network client does
        scheduler.stop_cyclic_loop()
        return codes

    codes = asyncio.run(asyncio.wait_for(scenario(), 10))
    assert codes[0] == 200
    assert len(codes) > 1 and set(codes[1:]) == {429}
    assert mock_service.process_reading.call_count == 1


# ----- Synthetic generation -----


def test_synthetic_refusals(test_client, clock, monkeypatch):
    """409 while a generation runs, 429 right after it, accepted after the cool-down."""
    release = threading.Event()

    class Generator:
        def __init__(self, base_dir):
            pass

        def generate(self, **kwargs):
            release.wait(5)
            return {}

    def wait_until_idle():
        deadline = time.monotonic() + 5
        while synthetic_routes._generation_status["running"] and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not synthetic_routes._generation_status["running"]

    monkeypatch.setattr(synthetic_routes, "SyntheticGenerator", Generator)
    monkeypatch.setattr(synthetic_routes, "get_training_manager", lambda: SimpleNamespace(active_training_job=None))
    synthetic_routes._generation_status["running"] = False

    assert test_client.post("/api/synthetic/generate", json=GENERATE).status_code == 200
    assert test_client.post("/api/synthetic/generate", json=GENERATE).status_code == 409
    release.set()
    wait_until_idle()

    again = test_client.post("/api/synthetic/generate", json=GENERATE)
    assert again.status_code == 429
    assert again.headers["Retry-After"] == "10"
    assert again.json()["success"] is False
    assert not synthetic_routes._generation_status["running"]

    clock.now += 10
    assert test_client.post("/api/synthetic/generate", json=GENERATE).status_code == 200
    wait_until_idle()


# ----- Mislabel scan -----


def test_scan_leaves_the_event_loop_free(test_client, clock, monkeypatch):
    """/health answers during a scan, a second scan is refused with 409 and the first one completes."""
    started, release = threading.Event(), threading.Event()

    def slow_scan(model_type, training_path):
        started.set()
        assert release.wait(10)
        return {"suspects": [], "total_scanned": 7, "total_suspects": 0}

    monkeypatch.setattr(models_routes, "scan_mislabeled", slow_scan)

    async def scenario():
        async with async_client(test_client) as client:
            scan = asyncio.create_task(client.post(SCAN_URL, json={"type": "digits"}))
            while not started.is_set():
                assert not scan.done(), scan.result().text
                await asyncio.sleep(0.01)
            health = await asyncio.wait_for(client.get("/health"), 1)
            second = await asyncio.wait_for(client.post(SCAN_URL, json={"type": "arrows"}), 1)
            assert not scan.done()
            release.set()
            first = await scan
            third = await client.post(SCAN_URL, json={"type": "digits"})
            return health, second, first, third

    health, second, first, third = asyncio.run(scenario())
    assert health.status_code == 200
    assert second.status_code == 409
    assert second.json()["message"] == "A mislabel scan is already running"
    assert first.status_code == 200 and first.json()["total_scanned"] == 7
    assert third.status_code == 429 and third.headers["Retry-After"] == "10"


def test_scan_model_has_its_own_infer_request(monkeypatch):
    """The scan never shares the infer request of the readings; the original model stays untouched."""
    monkeypatch.setattr(openvino, "CompiledModel", lambda other: ("copy of", other))
    model = object.__new__(inference.Classifier)
    model.compiled = "compiled"
    model.classes = ["0"]
    clone = inference.with_own_infer_request(model)
    assert clone.compiled == ("copy of", "compiled")
    assert clone.classes == ["0"]
    assert model.compiled == "compiled"

    detector = object()
    assert inference.with_own_infer_request(detector) is detector


# ----- Training queue -----


@pytest.fixture
def busy_manager(monkeypatch):
    """TrainingManager with a job in progress; nothing is trained."""
    monkeypatch.setattr(training_manager, "get_model_manager", MagicMock())
    manager = TrainingManager()
    manager.active_training_job = SimpleNamespace(status=JobStatus.RUNNING)
    monkeypatch.setattr(training_routes, "get_training_manager", lambda: manager)
    return manager


def test_full_queue_refuses_and_stays_unchanged(busy_manager):
    positions = [busy_manager.start_training({"n": n})["queue_position"] for n in range(MAX_QUEUED_TRAININGS)]
    assert positions == [1, 2, 3, 4, 5]
    before = busy_manager.get_queue()
    with pytest.raises(TrainingQueueFull):
        busy_manager.start_training({"n": 99})
    assert busy_manager.get_queue() == before


def test_full_queue_answers_409(test_client, busy_manager):
    """Jobs queue without a cool-down (matrix training) up to the limit; a freed place can be used again."""
    codes = [test_client.post("/api/training/start", json=TRAINING).status_code for _ in range(6)]
    assert codes == [200] * 5 + [409]
    refused = test_client.post("/api/training/start", json=TRAINING)
    assert refused.json() == {"success": False, "message": "The training queue is full (5 jobs are waiting)"}
    assert len(busy_manager.get_queue()) == 5

    assert test_client.delete("/api/training/queue/0").status_code == 200
    assert test_client.post("/api/training/start", json=TRAINING).json()["queue_position"] == 5
