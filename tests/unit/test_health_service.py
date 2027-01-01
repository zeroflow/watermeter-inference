"""Health of the running service: rejections, a hanging reading, failures by stage, reset and manual values."""

import asyncio
import copy
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import paho.mqtt.client
import pytest
import yaml

from tests.unit.reading_scenarios import ROOT, Clock, bench
from tests.unit.test_consecutive_failures import make_failing_service, make_succeeding
from tests.unit.test_mqtt_availability import TOPIC, make_publisher
from watermeter import scheduling
from watermeter.elapsed import AcceptedAt
from watermeter.image_pipeline import ImagePipeline
from watermeter.scheduling import SchedulingManager

SNAPSHOT = Path(__file__).parent.parent / "fixtures" / "meter_snapshot.jpg"


def accepted_before(svc, seconds):
    svc._state.accepted_at = AcceptedAt(datetime.now() - timedelta(seconds=seconds), time.monotonic() - seconds)


@pytest.fixture
def service():
    svc = make_failing_service()
    svc.config["images"]["src"] = "http://camera/img.jpg"
    svc.config["trigger"] = {"mode": "cyclic", "cyclic_interval": 60}
    svc._state.started_at -= 3 * 86400
    accepted_before(svc, 0)
    svc.previous_value = 1.0
    return svc


def read(svc, times=1):
    for _ in range(times):
        asyncio.run(svc.process_reading())
    return svc.current_state["health"]


def test_ten_rejections_are_a_problem_and_one_accepted_reading_clears_it(service):
    make_succeeding(service, accepted=False)
    assert read(service, 9)["problem"] is False
    health = read(service)
    assert health["reason"] == "rejected_repeatedly"
    assert "10 readings" in health["message"] and "too high" in health["message"]
    make_succeeding(service)
    assert read(service)["reason"] == "ok"
    assert service.current_state["is_live"] is True


def test_rejection_does_not_change_the_last_good_reading(service):
    make_succeeding(service, accepted=False)
    before = service.refresh_health().last_good_reading
    assert read(service)["last_good_reading"] == before


def test_camera_failure_names_the_camera(service):
    service.fetch_whole_image = AsyncMock(return_value=None)
    health = read(service)
    assert health["reason"] == "pipeline_failed" and "camera" in health["message"]


@pytest.mark.parametrize("cut", [slice(0, 0), slice(0, 1000), slice(0, -100)], ids=["empty", "start", "end missing"])
def test_broken_image_names_the_camera(service, cut):
    service._image_pipeline = ImagePipeline(service.config)
    service.process_whole_image = service._image_pipeline.process_whole_image
    service.fetch_whole_image = AsyncMock(return_value=SNAPSHOT.read_bytes()[cut])
    health = read(service)
    assert health["reason"] == "pipeline_failed"
    assert health["message"].startswith("The camera did not deliver an image")
    assert "NoneType" not in str(service.current_state["warnings"])


def test_failure_stages(service):
    assert "aligned" in read(service)["message"]
    make_succeeding(service)
    service.run_inference = AsyncMock(side_effect=RuntimeError("model crashed"))
    assert "model crashed" in read(service)["message"]
    service.run_inference = AsyncMock(return_value={})
    service.calculate_total = MagicMock(side_effect=ValueError("boom"))
    assert read(service)["message"] == "The reading failed with an unexpected error: boom."
    make_succeeding(service)
    assert read(service)["problem"] is False


def test_missing_reference_is_shown_everywhere(service, tmp_path):
    """Home, the API and the health message say what is missing and how to repair it; nothing is accepted."""
    service.config["alignment"] = {"method": "features"}
    service._image_pipeline = ImagePipeline(service.config)
    service._image_pipeline.REFERENCE_PATH = tmp_path / "reference_raw.jpg"
    service.process_whole_image = service._image_pipeline.process_whole_image
    service.fetch_whole_image = AsyncMock(return_value=SNAPSHOT.read_bytes())
    hint = "Take a new reference image on the ROI page, then check that all regions still fit."

    health = read(service)
    assert health["problem"] is True and hint in health["hint"]
    assert "the reference image is missing" in health["message"]
    service.run_inference.assert_not_called()
    assert service.previous_value == 1.0

    status = service.reading_view().status
    assert hint in status.action and "the reference image is missing" in status.title

    publisher = make_publisher()
    publisher.start()
    publisher.publish_health(service.refresh_health())
    client = paho.mqtt.client.Client.return_value
    sent = next(json.loads(c.args[1]) for c in client.publish.call_args_list if c.args[0] == f"{TOPIC}/health")
    assert sent["problem"] is True and hint in sent["hint"]


def test_home_assistant_sees_failed_alignments_and_the_recovery(service):
    publisher = make_publisher()
    publisher.start()
    client = paho.mqtt.client.Client.return_value
    for _ in range(3):
        read(service)
    publisher._meter_state.current_state = service.current_state
    publisher.publish_health(service.refresh_health())
    make_succeeding(service)
    read(service)
    publisher.publish_health(service.refresh_health())
    sent = [json.loads(c.args[1]) for c in client.publish.call_args_list if c.args[0] == f"{TOPIC}/health"]
    assert (sent[0]["status"], sent[0]["consecutive_alignment_failures"]) == ("alignment_failed", 3)
    assert sent[1]["status"] in ("ok", "warning") and sent[1]["consecutive_alignment_failures"] == 0


def test_health_does_not_flap_while_the_next_reading_runs(service):
    """During a reading the status of the previous one stands."""
    service.fetch_whole_image = AsyncMock(return_value=None)
    read(service)
    seen = []

    async def fetch():
        seen.append(service.refresh_health().reason)
        return None

    service.fetch_whole_image = fetch
    read(service)
    assert seen == ["pipeline_failed"]


def test_timer_reports_a_problem_while_a_reading_hangs(service, monkeypatch):
    """The health loop needs neither the processing lock nor a finished reading."""
    monkeypatch.setattr(scheduling, "HEALTH_INTERVAL_S", 0.01)
    accepted_before(service, 1799.9)
    published = []
    service._mqtt.publish_health = lambda health: published.append(health.reason)

    async def scenario():
        async def never():
            await asyncio.Event().wait()

        service.fetch_whole_image = never
        service.processing_lock = asyncio.Lock()
        reading = asyncio.create_task(service.process_reading())
        scheduler = SchedulingManager(60, service.process_reading, MagicMock(), service.update_health)
        scheduler.start_health_loop()
        await asyncio.sleep(0.4)
        assert service.processing_lock.locked()
        scheduler.stop_health_loop()
        reading.cancel()
        await asyncio.gather(reading, return_exceptions=True)

    asyncio.run(scenario())
    assert published[0] == "ok"
    assert "reading_too_old" in published


def test_health_loop_survives_an_error(monkeypatch):
    monkeypatch.setattr(scheduling, "HEALTH_INTERVAL_S", 0.001)
    fn = MagicMock(side_effect=RuntimeError("x"))

    async def scenario():
        scheduler = SchedulingManager(60, MagicMock(), MagicMock(), fn)
        scheduler.start_health_loop()
        await asyncio.sleep(0.05)
        scheduler.stop_health_loop()

    asyncio.run(scenario())
    assert fn.call_count > 1


def test_manual_value_counts_as_accepted_and_reset_restarts_the_age(service):
    service._rate_tracker = MagicMock()
    service._state_store = None
    accepted_before(service, 2 * 86400)
    service.consecutive_rejections = 50
    assert service.refresh_health().problem
    asyncio.run(service.set_manual_value(65.0))
    assert service.current_state["health"]["reason"] == "ok"

    accepted_before(service, 2 * 86400)
    asyncio.run(service.reset_previous_value())
    health = service.current_state["health"]
    assert health["reason"] == "ok" and health["last_good_reading"] is None


@pytest.mark.parametrize(
    "change, text",
    [
        (lambda c: c["images"].update(src=""), "camera address"),
        (lambda c: c["images"].update(src="http://192.168.x.x/img.jpg"), "camera address"),
        (lambda c: c["detection"]["digits"].update(rois=[]), "digit regions"),
    ],
)
def test_unfinished_setup_is_named(service, change, text):
    change(service.config)
    health = service.refresh_health()
    assert health.reason == "setup_incomplete" and text in health.message


def test_fresh_install_asks_for_the_setup_and_not_for_a_reference_image(tmp_path, monkeypatch):
    """The shipped config asks for alignment, but has neither regions nor a reference image."""
    shipped = yaml.safe_load((ROOT / "config.yaml").read_text())
    assert shipped["alignment"]["method"] == "features" and not shipped["detection"]["digits"]["rois"]
    monkeypatch.setattr(ImagePipeline, "REFERENCE_PATH", tmp_path / "reference_raw.jpg")

    async def run():
        with bench(tmp_path, monkeypatch, detection=shipped["detection"]) as b:
            b.service.fetch_whole_image = AsyncMock(return_value=SNAPSHOT.read_bytes())
            await b.service.process_reading()
            b.service.fetch_whole_image.assert_not_called()
            return b.service.refresh_health()

    health = asyncio.run(run())
    assert health.reason == "setup_incomplete" and "no digit regions" in health.message


def test_missing_models_are_named(service, monkeypatch):
    monkeypatch.setattr("watermeter.watermeter_service.get_inference_service", lambda: MagicMock(models_loaded=False))
    assert "no recognition models" in service.refresh_health().message


def test_health_update_never_raises(service):
    service._mqtt.publish_health = MagicMock(side_effect=RuntimeError("broker"))
    service.update_health()


def test_time_of_the_setup_is_no_wait_for_a_reading(tmp_path, monkeypatch):
    """36 min of setup, then 29 min without an accepted reading: only the time after the setup counts."""

    async def scenario():
        with bench(tmp_path, monkeypatch, trigger={"mode": "mqtt"}) as b:
            service = b.service
            rois = service.config["detection"]["digits"].pop("rois")
            assert service.refresh_health().reason == "setup_incomplete"
            Clock.advance(20 * 60)
            finished = copy.deepcopy(service.config)
            finished["detection"]["digits"]["rois"] = rois
            service.reload_config(finished)
            Clock.advance(16 * 60)  # at the MQTT step: no reading starts by itself so far
            skipped = copy.deepcopy(finished)
            skipped["trigger"]["mode"] = "cyclic"
            service.reload_config(skipped)
            for minutes, reason in ((0, "ok"), (29, "ok"), (2, "reading_too_old")):
                Clock.advance(minutes * 60)
                health = service.refresh_health()
                assert health.reason == reason
            assert "for 31 min" in health.message

    asyncio.run(scenario())


def test_a_saved_setting_does_not_start_the_wait_again(tmp_path, monkeypatch):
    async def scenario():
        with bench(tmp_path, monkeypatch, trigger={"mode": "cyclic"}) as b:
            for _ in range(4):
                Clock.advance(10 * 60)
                b.service.reload_config(copy.deepcopy(b.service.config))
            assert b.service.refresh_health().reason == "reading_too_old"

    asyncio.run(scenario())
