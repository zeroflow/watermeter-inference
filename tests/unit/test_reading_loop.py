"""Robustness of the reading loop: resets, time limit, merged triggers, rate history, changed trigger settings."""

import asyncio
import copy
import heapq
import json
import shutil
import subprocess
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from tests.unit.test_consecutive_failures import make_failing_service, make_succeeding
from tests.unit.test_job_guard import async_client
from watermeter import config_utils, url_guard, watermeter_service
from watermeter.elapsed import AcceptedAt
from watermeter.image_pipeline import DEFAULT_MAX_FETCH_SECONDS, ImagePipeline
from watermeter.mqtt_publisher import MqttPublisher
from watermeter.persistence import StateStore
from watermeter.rate_tracker import RateTracker
from watermeter.scheduling import SchedulingManager, trigger_settings
from watermeter.watermeter_service import WatermeterService

ROOT = Path(__file__).resolve().parents[2]


class FakeClockLoop(asyncio.SelectorEventLoop):
    """Jumps to the next timer instead of waiting. Not for tests with threads or sockets."""

    now = 0.0

    def time(self):
        return self.now

    def _run_once(self):
        while self._scheduled and self._scheduled[0]._cancelled:
            self._timer_cancelled_count -= 1
            heapq.heappop(self._scheduled)._scheduled = False
        if not self._ready and self._scheduled:
            self.now = max(self.now, self._scheduled[0]._when)
        super()._run_once()


def run_with_fake_clock(coro):
    with asyncio.Runner(loop_factory=FakeClockLoop) as runner:
        return runner.run(coro)


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


class Camera:
    """Holds every image back until it is released."""

    def __init__(self):
        self.requests = 0
        self._release = asyncio.Semaphore(0)

    async def fetch(self):
        self.requests += 1
        await self._release.acquire()
        return b"jpeg"

    def release(self, count=1):
        for _ in range(count):
            self._release.release()

    async def wait_for_request(self, number):
        while self.requests < number:
            await asyncio.sleep(0.001)


@pytest.fixture
def service(tmp_path):
    """Every reading is accepted as 1.234; state on disk."""
    svc = make_failing_service()
    make_succeeding(svc)
    svc.config["images"]["src"] = "http://camera/img.jpg"
    svc._state_store = StateStore(str(tmp_path / "state.json"))
    svc._rate_tracker = RateTracker()
    svc.previous_value = 1.0
    svc.last_update_time = datetime.now()
    return svc


@pytest.fixture
def camera(service):
    camera = Camera()
    service.fetch_whole_image = camera.fetch
    return camera


# ----- 1.1 Reset and manual value -----


def serve(monkeypatch, service):
    monkeypatch.setattr(watermeter_service, "get_service", lambda: service)


def test_http_reset_during_a_reading_wins(service, camera, test_client, monkeypatch):
    serve(monkeypatch, service)

    async def scenario():
        reading = asyncio.create_task(service.process_reading())
        await camera.wait_for_request(1)
        async with async_client(test_client) as client:
            reset = asyncio.create_task(client.post("/api/reset"))
            await asyncio.sleep(0.05)
            assert not reset.done() and service.previous_value == 1.0
            camera.release()
            assert (await reset).status_code == 200
        await reading

    asyncio.run(scenario())
    assert service.previous_value is None and len(service._rate_tracker) == 0
    assert service._state_store.load() == (None, None)


def test_http_manual_value_during_a_reading_wins(service, camera, test_client, monkeypatch):
    serve(monkeypatch, service)

    async def scenario():
        reading = asyncio.create_task(service.process_reading())
        await camera.wait_for_request(1)
        async with async_client(test_client) as client:
            answer = asyncio.create_task(client.post("/api/set-value", json={"value": 7.5}))
            await asyncio.sleep(0.05)
            assert not answer.done()
            camera.release()
            answer = await answer
        await reading
        return answer

    answer = asyncio.run(scenario())
    assert answer.status_code == 200 and answer.json()["value"] == 7.5
    assert service.previous_value == 7.5
    assert service._state_store.load()[0] == 7.5
    assert [value for value, _ in service._state_store.load_rate_history(7.5, 5)] == [7.5]


def make_publisher(service, mode="mqtt"):
    config = {
        "mqtt": {"trigger_topic": "wm/trigger", "trigger_payload": "go", "reset_topic": "wm/reset"},
        "trigger": {"mode": mode},
        "homeassistant": {"enabled": False},
    }
    confirmation = MagicMock()
    confirmation.get_config.return_value = {"enabled": False, "response_topic": "wm/confirm"}
    publisher = MqttPublisher(
        config, MagicMock(), MagicMock(), confirmation, service.process_reading, service.reset_previous_value
    )
    publisher.mqtt_client = MagicMock()
    return publisher


def send(publisher, topic, payload=b"go"):
    """Deliver a message like paho does: from another thread."""
    message = SimpleNamespace(topic=topic, payload=payload)
    thread = threading.Thread(target=publisher.on_message, args=(None, None, message))
    thread.start()
    thread.join()


def test_mqtt_reset_during_a_reading_runs_before_the_waiting_reading(service, camera):
    """Whether the further trigger came before or after the reset: it sets the new baseline."""

    async def scenario(first, second):
        service.previous_value = 1.0
        service.processing_lock = asyncio.Lock()
        baselines = []
        service.evaluate_plausibility.side_effect = lambda total, raw_values: (
            baselines.append(service.previous_value) or service.evaluate_plausibility.return_value
        )
        publisher = make_publisher(service)
        publisher.loop = asyncio.get_running_loop()
        camera.__init__()
        send(publisher, "wm/trigger")
        await camera.wait_for_request(1)
        send(publisher, first)
        send(publisher, second)
        await settle()
        camera.release(2)
        await camera.wait_for_request(2)
        while service._reading_active:
            await asyncio.sleep(0.001)
        return baselines

    assert asyncio.run(scenario("wm/trigger", "wm/reset")) == [1.0, None]
    assert asyncio.run(scenario("wm/reset", "wm/trigger")) == [1.0, None]
    assert service.previous_value == 1.234


def test_mqtt_reset_without_a_reading(service):
    async def scenario():
        publisher = make_publisher(service)
        publisher.loop = asyncio.get_running_loop()
        send(publisher, "wm/reset", b"")
        await settle()

    asyncio.run(scenario())
    assert service.previous_value is None


def test_page_shows_that_it_waits():
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    result = subprocess.run(
        ["node", "tests/unit/js/meter_action_check.js", "watermeter/static/config-editor.js"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# ----- 1.2 Time limit -----


@asynccontextmanager
async def slow_camera(seconds_per_byte, body=b"x" * 1000):
    """HTTP server that sends its body byte by byte."""

    async def handle(reader, writer):
        try:
            while await reader.readuntil(b"\r\n\r\n"):
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body))
                for byte in body:
                    writer.write(bytes([byte]))
                    await writer.drain()
                    await asyncio.sleep(seconds_per_byte)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/img.jpg"
    finally:
        server.close()


def images_config(**changes):
    return {"digits": ["d1", "d2"], "arrows": ["a1"], "fetch_delay": 0, "timeout": 0.25, **changes}


@pytest.fixture
def allow_loopback(monkeypatch):
    monkeypatch.setattr(url_guard, "check_url", AsyncMock(return_value=["127.0.0.1"]))


@pytest.mark.parametrize("separate", [False, True])
def test_endlessly_slow_camera_fails_the_reading(service, allow_loopback, separate):
    """The other timeout never fires, because bytes keep coming."""

    async def scenario():
        async with slow_camera(0.02) as url:
            service.config["images"] = images_config(src=url, process_separate=separate, max_fetch_seconds=0.5)
            service._image_pipeline = ImagePipeline(service.config)
            del service.fetch_whole_image
            started = asyncio.get_running_loop().time()
            await asyncio.wait_for(service.process_reading(), 10)
            return asyncio.get_running_loop().time() - started

    assert 0.45 < asyncio.run(scenario()) < 5
    assert service.current_state["status"] == "error" and service.current_state["processing"] is False
    assert service.previous_value == 1.0
    service.run_inference.assert_not_called()
    health = service.current_state["health"]
    assert health["reason"] == "pipeline_failed"
    assert "camera" in health["message"] and "within 0.5 s" in health["message"]


def test_limit_covers_all_separate_images(allow_loopback):
    """Each image is fast enough, all together are not. The images that arrived are not used."""

    async def scenario():
        async with slow_camera(0.02, body=b"x" * 10) as url:
            pipeline = ImagePipeline({"images": images_config(src=url, max_fetch_seconds=0.45)})
            with pytest.raises(TimeoutError, match="within 0.45 s"):
                await pipeline.fetch_images()
            pipeline.config["images"]["max_fetch_seconds"] = 20
            assert len(await pipeline.fetch_images()) == 3
            assert await pipeline.fetch_whole_image() == b"x" * 10

    asyncio.run(scenario())


@pytest.mark.parametrize("value", [None, 0, -5, "60", True, float("nan"), float("inf"), [], "absent"])
def test_default_limit(value, monkeypatch):
    """Also for an unusable value: neither no limit nor a limit that fails every reading."""
    limits = []
    timeout = asyncio.timeout
    monkeypatch.setattr(asyncio, "timeout", lambda delay: limits.append(delay) or timeout(delay))
    monkeypatch.setattr("watermeter.image_pipeline.fetch", AsyncMock(return_value=SimpleNamespace(content=b"x")))
    images = {"src": "http://camera/img.jpg"} | ({} if value == "absent" else {"max_fetch_seconds": value})
    assert asyncio.run(ImagePipeline({"images": images}).fetch_whole_image()) == b"x"
    assert limits == [DEFAULT_MAX_FETCH_SECONDS] == [120]


def test_limit_is_documented():
    key = config_utils.get_config_schema()["properties"]["images"]["properties"]["max_fetch_seconds"]
    assert key["exclusiveMinimum"] == 0
    assert yaml.safe_load((ROOT / "config.yaml").read_text())["images"]["max_fetch_seconds"] == 120


# ----- 1.3 Merged triggers -----


def test_burst_of_triggers_leads_to_one_more_reading(service, camera):
    async def scenario():
        publisher = make_publisher(service)
        publisher.loop = asyncio.get_running_loop()
        send(publisher, "wm/trigger")
        await camera.wait_for_request(1)
        for _ in range(20):
            send(publisher, "wm/trigger")
        await settle()
        camera.release(10)
        while service._reading_active:
            await asyncio.sleep(0.001)
        await settle()
        assert camera.requests == 2
        await service.process_reading()  # and the merging is over
        assert camera.requests == 3

    asyncio.run(scenario())


def test_waiting_reading_follows_a_failed_one(service):
    results = [None, b"jpeg"]

    async def fetch():
        if len(results) == 2:
            await service.process_reading()  # a trigger during the first reading
        return results.pop(0)

    service.fetch_whole_image = fetch
    asyncio.run(service.process_reading())
    assert results == [] and service.current_state["status"] == "ok"


def test_cyclic_tick_during_a_reading_is_dropped(service, camera):
    async def scenario():
        reading = asyncio.create_task(service.process_reading())
        await camera.wait_for_request(1)
        await service._cyclic_reading()
        camera.release(5)
        await reading
        assert camera.requests == 1
        await service._cyclic_reading()
        assert camera.requests == 2

    asyncio.run(scenario())


# ----- 1.4 Rate history over a restart -----


@pytest.fixture
def config_file(tmp_path):
    config = yaml.safe_load((ROOT / "tests/fixtures/oneshot_config.yaml").read_text())
    config["persistence"] = {"enabled": True, "state_file": str(tmp_path / "state.json")}
    config["plausibility"].update(rate_history_size=5, max_rate_per_hour=1.5)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config))
    return path


def write_state(tmp_path, **extra):
    state = {"previous_value": 1.6, "last_update_time": datetime.now().isoformat(), "published_value": 1.6, **extra}
    (tmp_path / "state.json").write_text(json.dumps(state))


def test_restart_keeps_the_consumption_rate(config_file, tmp_path):
    """High consumption before the restart: leak and rate are judged by it, as if there had been no restart."""
    before = WatermeterService(str(config_file))
    now = datetime.now()
    for minutes, value in ((9, 1.0), (6, 1.2), (3, 1.4), (0, 1.6)):
        before._rate_tracker.add(value, now - timedelta(minutes=minutes))
    before.previous_value, before.last_update_time = 1.6, now
    before.state_store.save(1.6, now, published_value=1.6, rate_history=before._rate_tracker.history)

    after = WatermeterService(str(config_file))
    assert after._rate_tracker.history == before._rate_tracker.history
    assert after._check_sustained_consumption()
    verdict = after.evaluate_plausibility(1.7, {})
    assert not verdict.is_valid and "avg: 4.00" in verdict.warnings[0]


@pytest.mark.parametrize("extra", [{}, {"rate_history": None}, {"rate_history": [["x"], 5]}])
def test_restart_with_an_older_or_damaged_state(config_file, tmp_path, extra):
    write_state(tmp_path, **extra)
    service = WatermeterService(str(config_file))
    assert service.previous_value == 1.6 and len(service._rate_tracker) == 0


def test_accepted_reading_and_reset_reach_the_file(service):
    asyncio.run(service.process_reading())
    assert service._state_store.load_rate_history(1.234, 5) == service._rate_tracker.history != []
    asyncio.run(service.reset_previous_value())
    assert service._state_store.load() == (None, None)
    assert service._state_store.load_rate_history(1.234, 5) == []
    assert service._state_store.load_published_value() == 1.234  # Home Assistant still has it


@pytest.mark.parametrize("answer, values", [("reject", [1.5]), ("correct:1.55", [1.5, 1.55]), ("timeout", [1.5])])
def test_answer_to_a_confirmation_reaches_the_file(config_file, tmp_path, answer, values):
    """The entry of a refused reading must not come back with the next start."""
    service = WatermeterService(str(config_file))
    before = datetime.now() - timedelta(minutes=5)
    service._rate_tracker.add(1.5, before)
    service._rate_tracker.add(1.6)
    service.previous_value, service.last_update_time = 1.6, datetime.now()
    service.state_store.save(1.6, service.last_update_time, rate_history=service._rate_tracker.history)
    service._pending_confirmation = {
        "value": 1.6,
        "raw_values": {},
        "warnings": [],
        "predictions": {},
        "previous_value_before": 1.5,
        "accepted_at_before": AcceptedAt(before),
    }
    if answer == "timeout":
        service._do_confirmation_timeout()
    else:
        service._handle_confirmation_response(answer)
    stored = json.loads((tmp_path / "state.json").read_text())
    assert [value for value, _ in stored["rate_history"]] == values


# ----- 1.5 Changed trigger settings -----


@pytest.fixture
def reloadable(config_file):
    """Real service whose readings only note the time."""
    service = WatermeterService(str(config_file))
    service.starts = []

    async def read():
        service.starts.append(asyncio.get_running_loop().time())

    service._read_once = read

    def change(**trigger):
        config = copy.deepcopy(service.config)
        config["trigger"].update(trigger)
        service.reload_config(config)

    service.change = change
    return service


def test_new_interval_counts_from_the_change(reloadable):
    async def scenario():
        reloadable.start_cyclic_loop()
        await asyncio.sleep(310)
        reloadable.change(cyclic_interval=20)
        await asyncio.sleep(45)
        reloadable.change(cyclic_interval=1000)
        await asyncio.sleep(1001)
        reloadable.stop_cyclic_loop()

    run_with_fake_clock(scenario())
    assert reloadable.starts == [300, 330, 350, 1355]


def test_unchanged_settings_do_not_postpone_readings(reloadable):
    async def scenario():
        reloadable.start_cyclic_loop()
        for _ in range(10):
            await asyncio.sleep(100)
            reloadable.change()
        reloadable.change(mode="both")  # still cyclic
        await asyncio.sleep(250)
        reloadable.stop_cyclic_loop()

    run_with_fake_clock(scenario())
    assert reloadable.starts == [300, 600, 900, 1200]


@pytest.mark.parametrize("old", ["mqtt", "cyclic", "both"])
@pytest.mark.parametrize("new", ["mqtt", "cyclic", "both"])
def test_each_change_of_mode(reloadable, old, new):
    """The cyclic loop and the subscription to the trigger topic follow the mode."""
    client = reloadable.mqtt_client = MagicMock()
    subscribed = set()
    client.subscribe.side_effect = lambda topic, qos: subscribed.add(topic)
    client.unsubscribe.side_effect = subscribed.discard

    async def scenario():
        reloadable.change(mode=old)
        subscribed.clear()
        reloadable.on_mqtt_connect(client, None, None, 0, None)
        reloadable.start_cyclic_loop()
        await asyncio.sleep(100)
        reloadable.change(mode=new)
        await asyncio.sleep(301)
        reloadable.stop_cyclic_loop()

    run_with_fake_clock(scenario())
    was_cyclic, is_cyclic = old != "mqtt", new != "mqtt"
    assert reloadable.starts == ([] if not is_cyclic else [300] if was_cyclic else [400])
    assert ("watermeter/status" in subscribed) == (new != "cyclic")
    assert "watermeter/reset" in subscribed


def test_change_during_a_reading_does_not_cancel_it(reloadable):
    finished = []

    async def read():
        await asyncio.sleep(50)
        finished.append(asyncio.get_running_loop().time())

    reloadable._read_once = read

    async def scenario():
        reloadable.start_cyclic_loop()
        await asyncio.sleep(310)  # the reading runs from 300 to 350
        reloadable.change(cyclic_interval=30)  # ticks at 340 (dropped) and 370
        await asyncio.sleep(115)
        assert finished == [350, 420]
        reloadable.change(mode="mqtt")
        await asyncio.sleep(1000)
        assert finished == [350, 420]

        reloadable.change(mode="cyclic")
        await asyncio.sleep(40)
        reloadable.change(mode="mqtt")
        await asyncio.sleep(1000)
        assert len(finished) == 3  # the last one ran to its end
        reloadable.stop_cyclic_loop()

    run_with_fake_clock(scenario())


def test_change_from_another_thread_and_after_the_stop():
    async def scenario():
        read = AsyncMock()
        scheduler = SchedulingManager(300, read, MagicMock())
        scheduler.update_cyclic(True, 10)  # before the start: the start passes the settings
        assert scheduler._cyclic_task is None
        scheduler.start_cyclic(False, 300)
        assert scheduler._cyclic_task is None
        thread = threading.Thread(target=scheduler.update_cyclic, args=(True, 10))
        thread.start()
        thread.join()
        assert scheduler._cyclic_task is None  # nothing happens in the foreign thread
        await settle()
        assert scheduler._cyclic_task.get_loop() is asyncio.get_running_loop()
        scheduler.stop_cyclic_loop()
        scheduler.update_cyclic(True, 5)
        assert scheduler._cyclic_task is None

    asyncio.run(scenario())


def test_loop_survives_a_failing_reading():
    async def scenario():
        read = AsyncMock(side_effect=RuntimeError("x"))
        scheduler = SchedulingManager(300, read, MagicMock())
        scheduler.start_cyclic(True, 10)
        await asyncio.sleep(35)
        scheduler.stop_cyclic_loop()
        assert read.call_count == 3

    run_with_fake_clock(scenario())


@pytest.mark.parametrize("value", [None, 0, -1, "60", True, float("nan")])
def test_unusable_interval_falls_back(value):
    assert trigger_settings({"trigger": {"mode": "cyclic", "cyclic_interval": value}}) == ("cyclic", 300)
    assert trigger_settings({"trigger": None}) == ("mqtt", 300)
