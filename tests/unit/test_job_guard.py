"""Limits on heavy actions: job guard, training queue limit, mislabel scan off the event loop."""

import asyncio
import re
import threading
import time
from pathlib import Path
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
from watermeter.training_manager import MAX_QUEUED_TRAININGS, JobStatus, TrainingManager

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
        cookies=dict(test_client.cookies),  # newer Starlette clients use another library with its own cookie class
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


class StubTraining:
    """Replaces the training itself: each job runs until ``finish`` is set or it is cancelled."""

    def __init__(self, manager):
        self.manager = manager
        self.finish = threading.Event()
        self.ran = []
        self.parallel = 0
        self.max_parallel = 0

    def __call__(self, job):
        self.parallel += 1
        self.max_parallel = max(self.max_parallel, self.parallel)
        job.status = JobStatus.RUNNING
        self.ran.append(job.config)
        while not self.finish.is_set() and not self.manager._training_cancel_flag.is_set():
            time.sleep(0.001)
        job.status = JobStatus.COMPLETED
        self.parallel -= 1

    def wait_until_idle(self):
        deadline = time.monotonic() + 10
        while self.manager._training_slot_taken and time.monotonic() < deadline:
            time.sleep(0.001)
        assert not self.manager._training_slot_taken


@pytest.fixture
def training(monkeypatch):
    """A real TrainingManager behind the routes; nothing is trained."""
    monkeypatch.setattr(training_manager, "get_model_manager", MagicMock())
    manager = TrainingManager()
    stub = StubTraining(manager)
    monkeypatch.setattr(manager, "_run_training", stub)
    monkeypatch.setattr(training_routes, "get_training_manager", lambda: manager)
    yield stub
    manager.clear_queue()
    stub.finish.set()
    stub.wait_until_idle()


def curated_matrix():
    """The jobs of "+ All Curated" for both types and all resolutions, read from the page itself."""
    package = Path(training_manager.__file__).parent
    script = (package / "static" / "training.js").read_text()
    curated = script[script.index("const CURATED_MODELS") : script.index("const CURATED_LABELS")]
    models = re.findall(r"value: '([^']+)'", curated)
    template = (package / "templates" / "training.html").read_text()
    block = template[template.index('id="matrix-resolutions"') : template.index('id="matrix-arch-tags"')]
    resolutions = [int(value) for value in re.findall(r'type="checkbox" value="(\d+)"', block)]
    assert len(models) >= 9 and len(resolutions) >= 4
    return [
        {**TRAINING, "model_type": model_type, "architecture": model, "resolution": resolution}
        for model_type in ("digits", "arrows")
        for model in models
        for resolution in resolutions
    ]


def test_curated_matrix_is_accepted_completely(test_client, clock, training):
    """Back to back, without a cool-down between the jobs, and every job runs once, in order, one at a time."""
    jobs = curated_matrix()
    answers = [test_client.post("/api/training/start", json=job) for job in jobs]
    assert {a.status_code for a in answers} == {200}
    assert [a.json()["queue_position"] for a in answers] == list(range(len(jobs)))

    training.finish.set()
    training.wait_until_idle()
    ran = [(c["model_type"], c["architecture"], c["resolution"]) for c in training.ran]
    assert ran == [(j["model_type"], j["architecture"], j["resolution"]) for j in jobs]
    assert training.max_parallel == 1


def test_one_job_beyond_the_limit_is_refused(test_client, clock, training):
    """409 with a reason, the queue is unchanged, and a freed place can be used again."""
    codes = {
        test_client.post("/api/training/start", json=TRAINING).status_code for _ in range(MAX_QUEUED_TRAININGS + 1)
    }
    assert codes == {200}
    before = training.manager.get_queue()
    assert len(before) == MAX_QUEUED_TRAININGS

    refused = test_client.post("/api/training/start", json=TRAINING)
    assert refused.status_code == 409
    assert refused.json() == {"success": False, "message": "The training queue is full (200 jobs are waiting)"}
    assert training.manager.get_queue() == before

    assert test_client.delete("/api/training/queue/0").status_code == 200
    assert test_client.post("/api/training/start", json=TRAINING).json()["queue_position"] == MAX_QUEUED_TRAININGS


def test_start_cancel_start_in_a_loop_gets_429(test_client, clock, training):
    """Each start would run at once, so the cool-down applies although the earlier job was cancelled."""
    codes = []
    for _ in range(4):
        answer = test_client.post("/api/training/start", json=TRAINING)
        codes.append(answer.status_code)
        if answer.status_code == 200:
            test_client.post("/api/training/cancel", params={"job_id": answer.json()["job_id"]})
        training.wait_until_idle()
    assert codes == [200, 429, 429, 429]
    assert answer.headers["Retry-After"] == "10"
    assert len(training.ran) == 1

    clock.now += 10
    assert test_client.post("/api/training/start", json=TRAINING).json()["queued"] is False


def test_job_that_is_accepted_but_not_running_yet_queues_the_next(clock, training, monkeypatch):
    """No gap between acceptance and the RUNNING status: the second matrix job is queued, not refused."""
    monkeypatch.setattr(training_manager.threading, "Thread", MagicMock())  # the job thread never gets to run
    before_start = MagicMock()
    assert training.manager.start_training(TRAINING, before_start)["queued"] is False
    assert training.manager.active_training_job.status == JobStatus.PENDING
    assert training.manager.start_training(TRAINING, before_start)["queue_position"] == 1
    before_start.assert_called_once()
    training.manager._training_slot_taken = False  # nothing ran, so nothing hands the slot on


def test_simultaneous_starts_run_one_job(clock, training):
    """Many threads at once: exactly one starts, the others are queued."""
    barrier = threading.Barrier(20)
    results, checks = [], []

    def before_start():
        checks.append(1)
        time.sleep(0.02)  # widens the window between the check and the start

    def start():
        barrier.wait()
        results.append(training.manager.start_training(dict(TRAINING), before_start))

    threads = [threading.Thread(target=start) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(r["queue_position"] for r in results) == list(range(20))
    assert len(checks) == 1

    training.finish.set()
    training.wait_until_idle()
    assert len(training.ran) == 20
    assert training.max_parallel == 1


def test_crash_while_saving_a_job_frees_the_slot(clock, training, monkeypatch):
    """An exception out of a job neither blocks later trainings nor the queued one."""
    first = threading.Event()

    def crash(job):
        first.wait(5)
        raise OSError("disk full")

    monkeypatch.setattr(training.manager, "_run_training", crash)
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    training.manager.start_training(TRAINING)
    training.manager.start_training(TRAINING)
    first.set()
    training.wait_until_idle()
    assert training.manager.get_queue() == []


def test_refused_start_leaves_the_manager_idle(clock, training):
    def refuse():
        raise JobRefused("too soon", 429, retry_after=3)

    with pytest.raises(JobRefused):
        training.manager.start_training(TRAINING, refuse)
    assert training.manager.active_training_job is None
    assert training.manager.start_training(TRAINING)["queued"] is False
