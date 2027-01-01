"""Recognition beside the event loop, and what happens when it hangs.

The models are fake, the lock, the threads and the service are real. Time is a counter that the tests move; nothing
here may end the test process, see conftest.py. All meter values are invented.
"""

import asyncio
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import cv2
import numpy as np
import pytest

from tests.unit.reading_scenarios import bench, dials, digits
from tests.unit.test_job_guard import async_client
from watermeter import inference, recognition, watermeter_service
from watermeter.inference import InferenceService
from watermeter.recognition import HANG_S, WAIT_S, ModelLock, RecognitionHangs, recognize_reading

HANGS = "The recognition has not answered for 2 minutes."
BLANK = cv2.imencode(".jpg", np.zeros((40, 40, 3), np.uint8))[1].tobytes()


class Model:
    """Answers with the class that is the image. ``hold`` makes every call wait until ``release``."""

    def __init__(self):
        self.calls = 0
        self.takes = 0  # seconds of the fake clock per call
        self.hangs_at = ()  # numbers of the calls that hang
        self.hanging = threading.Event()  # a call hangs right now
        self.release = threading.Event()
        self.clock = None

    def predict_from_bytes(self, image):
        self.calls += 1
        self.clock.now += self.takes
        if self.calls in self.hangs_at:
            self.hanging.set()
            assert self.release.wait(20)
            self.hanging.clear()
        if image == b"bad":
            raise ValueError("cannot be read")
        return {"class": image.decode(), "confidence": 0.99}

    def predict_detailed_from_bytes(self, image, top_k=3):
        return [self.predict_from_bytes(image)]


class Clock:
    now = 1000.0


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(recognition, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(recognition, "_LOOK_S", 0.005)
    return clock


@pytest.fixture
def model(clock):
    model = Model()
    model.clock = clock
    yield model
    model.release.set()


@pytest.fixture
def models(model, monkeypatch):
    service = InferenceService()
    service._digits_classifier = service._arrows_classifier = model
    monkeypatch.setattr(watermeter_service, "get_inference_service", lambda: service)
    return service


@pytest.fixture
def ended(monkeypatch):
    """Exit codes with which the process would have ended."""
    codes = []
    monkeypatch.setattr(recognition, "_exit", codes.append)
    return codes


def crops(value):
    images = {f"digit_{i + 1}": (c.encode(), "digits") for i, c in enumerate(digits(value))}
    return images | {f"analog_{i + 1}": (c.encode(), "arrows") for i, c in enumerate(dials(value))}


async def until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.001)


def run(tmp_path, monkeypatch, scenario, **sections):
    async def start():
        with bench(tmp_path, monkeypatch, homeassistant={"enabled": True}, **sections) as b:
            b.service._image_pipeline.config = b.service.config
            await scenario(b)

    asyncio.run(start())


async def read(b, value):
    """A reading with the real recognition."""
    b.camera_works()
    aligned = b.service.process_whole_image.return_value[1]
    b.service.process_whole_image = MagicMock(return_value=(crops(value), aligned))
    await b.service.process_reading()


async def read_and_hang(b, clock, model, value):
    """A reading whose recognition hangs for longer than the limit."""
    reading = asyncio.create_task(read(b, value))
    await until(model.hanging.is_set)
    clock.now += HANG_S - 1
    await asyncio.sleep(0.05)
    assert not reading.done(), "the limit is not reached yet"
    clock.now += 2
    await reading


def health(b):
    return b.service.current_state["health"]


# ----- Beside the event loop -----


@pytest.mark.parametrize("correction", [False, True])
def test_predictions_are_complete_and_a_bad_position_is_only_an_error(models, correction):
    images = {**crops(12.34), "digit_2": (b"bad", "digits")}
    config = {"correction": {"enabled": correction, "top_k": 3}}
    predictions = asyncio.run(recognize_reading(models, config, images, None))
    assert list(predictions) == list(images)
    bad = predictions.pop("digit_2")
    assert (bad["class"], bad["confidence"], bad["error"]) == ("ERROR", 0.0, "cannot be read")
    for position, prediction in predictions.items():
        assert prediction["class"].encode() == prediction["image_bytes"] == images[position][0]
        assert prediction["model"] == images[position][1] and ("top_k" in prediction) is correction


def test_pages_answer_during_the_recognition(tmp_path, monkeypatch, model, models, test_client):
    async def scenario(b):
        await b.start(12.34)
        model.hangs_at = (2,)
        reading = asyncio.create_task(read(b, 12.35))
        await until(model.hanging.is_set)
        async with async_client(test_client) as client:
            answer = await client.get("/health")
        assert answer.status_code == 200 and answer.json()["processing"] is True
        assert not reading.done()
        model.release.set()
        await reading
        assert b.service.previous_value == 12.35

    run(tmp_path, monkeypatch, scenario)


def test_a_reading_uses_the_config_from_its_beginning(tmp_path, monkeypatch, model, models):
    async def scenario(b):
        await b.start(12.34)
        model.hangs_at = (1,)
        reading = asyncio.create_task(b.service.run_inference(crops(12.35)))
        await until(model.hanging.is_set)
        changed = json.loads(json.dumps(b.service.config))
        changed["correction"] = {"enabled": True, "top_k": 3}
        b.service.config = changed
        model.release.set()
        assert not any("top_k" in p for p in (await reading).values())

    run(tmp_path, monkeypatch, scenario)


# ----- The limit -----


def test_slow_positions_are_no_hang(models, model):
    model.takes = HANG_S - 1
    predictions = asyncio.run(recognize_reading(models, {}, crops(12.34), None))
    assert len(predictions) == 7 and models.has_worked


def test_waiting_for_a_model_reload_is_no_hang(models, model, clock):
    async def scenario():
        with models.lock.models():
            reading = asyncio.create_task(recognize_reading(models, {}, crops(12.34), None))
            await asyncio.sleep(0.05)
            clock.now += 10 * HANG_S
            await asyncio.sleep(0.05)
            assert not reading.done() and model.calls == 0
        assert len(await reading) == 7

    asyncio.run(scenario())


def test_a_running_training_is_no_hang(models, model):
    """It takes the processor, but neither the lock nor the thread."""
    stop = threading.Event()
    busy = [threading.Thread(target=lambda: [None for _ in iter(stop.is_set, True)]) for _ in range(4)]
    for thread in busy:
        thread.start()
    try:
        assert len(asyncio.run(recognize_reading(models, {}, crops(12.34), None))) == 7
    finally:
        stop.set()
        for thread in busy:
            thread.join()


def test_a_hang_is_reported_and_the_rest_is_not_recognized(tmp_path, monkeypatch, clock, model, models, ended):
    async def scenario(b):
        await b.start(12.34)
        model.hangs_at = (3,)
        await read_and_hang(b, clock, model, 12.35)
        assert health(b)["problem"] is True and health(b)["message"] == HANGS
        assert b.service.current_state["status"] == "inference_failed" and b.service.previous_value == 12.34
        with monkeypatch.context() as patches:  # they fail at once, without a further thread
            patches.setattr(recognition, "threading", SimpleNamespace(Event=threading.Event))
            for _ in range(5):
                await read(b, 12.35)
                assert health(b)["message"] == HANGS
        assert model.calls == 3

        model.release.set()  # it answers after all
        await until(lambda: models.lock.busy_s == 0)
        await asyncio.sleep(0.05)
        assert model.calls == 3, "the reading was given up"
        await read(b, 12.35)
        assert b.service.previous_value == 12.35 and health(b)["reason"] == "ok"

    run(tmp_path, monkeypatch, scenario)
    assert ended == []


def test_a_hanging_test_on_the_roi_page_is_noticed_by_the_reading(tmp_path, monkeypatch, clock, model, models, ended):
    async def scenario(b):
        await b.start(12.34)
        model.hangs_at = (1,)
        threading.Thread(target=lambda: models.predict_from_bytes("digits", b"1"), daemon=True).start()
        await read_and_hang(b, clock, model, 12.35)
        assert health(b)["message"] == HANGS

    run(tmp_path, monkeypatch, scenario)


def test_a_reading_that_waits_behind_a_hang_has_no_predictions(models):
    models.predict_from_bytes = MagicMock(side_effect=RecognitionHangs(HANG_S))
    with pytest.raises(RecognitionHangs):
        asyncio.run(recognize_reading(models, {}, crops(12.34), None))


# ----- End of the process -----


def test_order_problem_offline_exit(tmp_path, monkeypatch, clock, model, models):
    events = []

    async def scenario(b):
        topic = b.service.config["homeassistant"]["publish_topic"]
        b.service._mqtt._availability_topic = f"{topic}/availability"

        def publish(sent_topic, payload, **kwargs):
            if sent_topic == f"{topic}/health":
                events.append(json.loads(payload)["message"])
            elif sent_topic == f"{topic}/availability":
                events.append(payload)
            return MagicMock()

        monkeypatch.setattr(recognition, "_exit", lambda code: events.append(code))
        await b.start(12.34)
        await read(b, 12.35)
        b.client.publish.side_effect = publish
        model.calls, model.hangs_at = 0, (1,)
        await read_and_hang(b, clock, model, 12.36)

    run(tmp_path, monkeypatch, scenario)
    assert events[-4:] == [HANGS, "online", "offline", 1]
    assert events.count(1) == 1


def test_the_process_ends_without_a_broker_too(ended):
    recognition.end_process(MagicMock(side_effect=RuntimeError("no broker")))
    assert ended == [1]


@pytest.mark.parametrize("hangs_at", [(1,), (4,), range(1, 100)], ids=["first position", "first dial", "always"])
def test_a_hang_after_the_start_never_ends_the_process(tmp_path, monkeypatch, clock, model, models, ended, hangs_at):
    """A driver that hangs only with the dial model has worked for the digits before."""

    async def scenario(b):
        await b.start(12.34)
        model.hangs_at = hangs_at
        await read_and_hang(b, clock, model, 12.35)
        for _ in range(20):
            clock.now += 60
            await read(b, 12.35)
            assert health(b)["message"] == HANGS
        assert not models.has_worked

    run(tmp_path, monkeypatch, scenario)
    assert ended == []


def test_a_reading_without_any_result_has_not_worked(models):
    asyncio.run(recognize_reading(models, {}, {"digit_1": (b"bad", "digits")}, None))
    assert not models.has_worked


# ----- Others that need the recognition -----


@pytest.fixture
def hanging(models, model, clock):
    """Somebody else's position has been running for longer than a page waits."""
    model.hangs_at = (1,)
    threading.Thread(target=lambda: models.predict_from_bytes("digits", b"1"), daemon=True).start()
    assert model.hanging.wait(5)
    clock.now += WAIT_S + 1
    return models


@pytest.mark.parametrize("kind", ["digit", "analog"])
def test_roi_test_answers_with_an_error(hanging, test_client, monkeypatch, kind):
    from watermeter.routes import roi

    monkeypatch.setattr(roi, "get_inference_service", lambda: hanging)
    monkeypatch.setattr(roi, "_load_corrected_reference", lambda _view: (np.zeros((40, 40, 3), np.uint8), 40, 40))
    region = {"x": 0.1, "y": 0.1, "width": 0.5, "height": 0.5}
    answer = test_client.post(f"/api/roi/{kind}-preview", json=region)
    assert answer.status_code == 500
    assert "has not answered for 6 s" in answer.json()["message"]


def test_roi_test_that_hangs_itself(models, model, clock):
    async def scenario():
        model.hangs_at = (1,)
        test = asyncio.create_task(recognition.recognize_image(models, "digits", b"1"))
        await until(model.hanging.is_set)
        clock.now += HANG_S + 1
        with pytest.raises(RecognitionHangs):
            await test

    asyncio.run(scenario())


def test_page_does_not_give_up_behind_many_short_positions(clock):
    lock = ModelLock()
    entered, leave = threading.Event(), threading.Event()

    def reading():
        with lock.models():  # keeps the lock over several positions, like a thread that is faster every time
            for _ in range(5):
                with lock.position():
                    clock.now += WAIT_S - 1
                    entered.set()
                    time.sleep(0.02)
        leave.set()

    thread = threading.Thread(target=reading)
    thread.start()
    assert entered.wait(5)
    with lock.position(WAIT_S):
        assert leave.wait(5)
    thread.join()


def test_model_change_answers_with_an_error_and_is_made_up_for(tmp_path, monkeypatch, hanging, model):
    async def scenario(b):
        hanging.reload_models = MagicMock(wraps=hanging.reload_models)
        changed = json.loads(json.dumps(b.service.config))
        changed["inference"]["arrows_mode"] = "opencv"
        changed["trigger"]["cyclic_interval"] = 1234
        with pytest.raises(RecognitionHangs, match="6 s. The change is saved and is used after a restart"):
            b.service.reload_config(changed)
        assert b.service.config is changed and b.service.cyclic_interval == 1234
        assert hanging.arrows_classifier is model
        model.release.set()
        await until(lambda: hanging.lock.busy_s == 0)
        again = json.loads(json.dumps(changed))
        assert b.service.reload_config(again)["models_reloaded"] is True
        assert isinstance(hanging.arrows_classifier, inference.OpenCVArrowDetector)
        assert b.service.reload_config(json.loads(json.dumps(again)))["models_reloaded"] is False

    run(tmp_path, monkeypatch, scenario)


def test_activating_a_model_answers_with_an_error(hanging, test_client, mock_service, monkeypatch):
    from watermeter.routes import models as routes

    monkeypatch.setattr(routes, "get_inference_service", lambda: hanging)
    monkeypatch.setattr(routes, "get_model_manager", lambda: MagicMock())
    monkeypatch.setattr(routes, "change_config", AsyncMock(side_effect=lambda change, apply: apply({"inference": {}})))
    mock_service.reload_config.return_value = {"models_reloaded": False}
    answer = test_client.post("/api/models/digits/m1/activate")
    assert answer.status_code == 500
    assert "is used after a restart" in answer.json()["message"]


def test_normal_stop_does_not_wait_for_the_thread(models, model, clock):
    """Also needed for a stop by Docker while the recognition hangs."""

    async def scenario():
        model.hangs_at = (1,)
        reading = asyncio.create_task(recognize_reading(models, {}, crops(12.34), None))
        await until(model.hanging.is_set)
        clock.now += HANG_S + 1
        with pytest.raises(RecognitionHangs):
            await reading

    asyncio.run(scenario())  # waits for asyncio.to_thread() threads, so it would not return
    assert model.hanging.is_set()
    assert all(t.daemon for t in threading.enumerate() if t.name == "recognition")
