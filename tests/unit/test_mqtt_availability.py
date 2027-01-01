"""Availability, health messages and identity in Home Assistant (call order; the broker side is checked by a script)."""

import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import paho.mqtt.client
import pytest

from watermeter.health import HealthResult
from watermeter.meter_state import MeterState
from watermeter.mqtt_publisher import _HA_ENTITIES, MqttPublisher

PACKAGE = Path(__file__).parents[2] / "watermeter"
TOPIC = "homeassistant/sensor/watermeter/state"
HEALTH = HealthResult(True, "pipeline_failed", "The camera.", "Check it.", "2026-11-05T12:00:00+01:00", 60)


def make_publisher(enabled=True, **homeassistant):
    config = {
        "mqtt": {
            "broker": "b",
            "port": 1883,
            "client_id": "c",
            "keepalive": 60,
            "trigger_topic": "t",
            "trigger_payload": "go",
            "reset_topic": "r",
        },
        "homeassistant": {
            "discovery_prefix": "homeassistant",
            "publish_topic": TOPIC,
            "device": {"name": "n", "manufacturer": "m", "model": "x"},
            **homeassistant,
        },
        "low_confidence": {"save_path": "/nonexistent"},
    }
    return MqttPublisher(
        config,
        MeterState(ha_publish_enabled=enabled),
        MagicMock(),
        MagicMock(get_config=MagicMock(return_value={"enabled": False})),
        MagicMock(),
        MagicMock(),
        get_health_fn=lambda: HEALTH,
    )


@pytest.fixture
def client():
    mock = paho.mqtt.client.Client.return_value
    mock.is_connected.return_value = True
    return mock


def names(client):
    return [c[0] for c in client.method_calls]


def published(client):
    return [(c.args[0], c.args[1], c.kwargs.get("retain")) for c in client.publish.call_args_list]


def discovery(client):
    return {t: json.loads(p) for t, p, _ in published(client) if t.endswith("/config")}


def test_will_is_set_before_connect(client):
    make_publisher().start()
    client.will_set.assert_called_once_with(f"{TOPIC}/availability", "offline", qos=1, retain=True)
    assert names(client).index("will_set") < names(client).index("connect_async") < names(client).index("loop_start")


def test_connect_publishes_entities_then_health_then_online(client):
    publisher = make_publisher()
    publisher.start()
    publisher.on_connect(client, None, None, 0, None)
    topics = [t for t, _, _ in published(client)]
    health, online = topics.index(f"{TOPIC}/health"), topics.index(f"{TOPIC}/availability")
    assert max(i for i, t in enumerate(topics) if t.endswith("/config")) < health < online
    assert published(client)[online] == (f"{TOPIC}/availability", "online", True)
    assert published(client)[health][2] is True


def test_stop_publishes_offline_and_waits_before_disconnecting(client):
    publisher = make_publisher()
    publisher.start()
    client.reset_mock()
    publisher.config = {}  # a reload has replaced the config already
    publisher.stop()
    client.publish.assert_called_once_with(f"{TOPIC}/availability", "offline", qos=1, retain=True)
    client.publish.return_value.wait_for_publish.assert_called_once_with(2.0)
    assert [n for n in names(client) if n in ("publish", "disconnect", "loop_stop")] == [
        "publish",
        "disconnect",
        "loop_stop",
    ]
    publisher.publish_health(HEALTH)
    assert client.publish.call_count == 1  # nothing says "online" after the stop


def test_instance_with_publishing_off_never_touches_the_availability(client):
    """It may share the default topics with the real instance."""
    publisher = make_publisher(enabled=False)
    publisher.start()
    publisher.on_connect(client, None, None, 0, None)
    publisher.publish_health(HEALTH)
    publisher.stop()
    client.will_set.assert_not_called()
    client.publish.assert_not_called()


def test_every_entity_but_the_connection_sensor_has_availability(client):
    publisher = make_publisher()
    publisher.start()
    publisher.publish_discovery()
    configs = discovery(client)
    assert len(configs) == len(_HA_ENTITIES)
    for topic, payload in configs.items():
        if "/mqtt_connected/" in topic:
            assert payload["state_topic"] == f"{TOPIC}/availability"
            assert (payload["payload_on"], payload["payload_off"]) == ("online", "offline")
            assert "availability_topic" not in payload and "value_template" not in payload
        else:
            assert payload["availability_topic"] == f"{TOPIC}/availability", topic


def test_health_entities(client):
    publisher = make_publisher()
    publisher.start()
    publisher.publish_discovery()
    configs = {t.split("/")[-2]: p for t, p in discovery(client).items()}
    assert configs["problem"]["expire_after"] == 300
    for object_id in ("problem", "last_good_reading", "pipeline_status", "status", "consecutive_alignment_failures"):
        assert configs[object_id]["state_topic"] == f"{TOPIC}/health"
    assert "value_json.reason" in configs["problem"]["json_attributes_template"]
    assert "value_json.last_error" in configs["pipeline_status"]["json_attributes_template"]


def test_health_payload(client):
    publisher = make_publisher()
    publisher.start()
    publisher._meter_state.current_state.update(
        pipeline_status="FAILED", failure_stage="alignment", failure_detail="low_confidence"
    )
    publisher.publish_health(HEALTH)
    payload = json.loads(published(client)[0][1])
    assert payload["problem"] is True and payload["reason"] == "pipeline_failed"
    assert payload["last_good_reading"] == HEALTH.last_good_reading
    assert payload["pipeline_status"] == "FAILED" and payload["last_error"] == "low_confidence"


def health_sent(client):
    return [json.loads(p) for t, p, _ in published(client) if t == f"{TOPIC}/health"]


def test_status_follows_the_reading_and_keeps_the_last_result_during_the_next(client):
    publisher = make_publisher()
    publisher.start()
    state = publisher._meter_state.current_state
    for status, failures in (("ok", 0), ("alignment_failed", 7), ("processing", 7), ("ok", 0)):
        state.update(status=status, consecutive_alignment_failures=failures)
        publisher.publish_health(HEALTH)
    sent = [(p["status"], p["consecutive_alignment_failures"]) for p in health_sent(client)]
    assert sent == [("ok", 0), ("alignment_failed", 7), ("alignment_failed", 7), ("ok", 0)]


def test_every_status_is_an_option_of_the_sensor():
    """Home Assistant refuses a value that is not in the list."""
    source = "".join((PACKAGE / f).read_text() for f in ("watermeter_service.py", "confirmation.py", "meter_state.py"))
    lines = re.findall(r'(?:current_state\["status"\] = |"status": )("[a-z_]+".*)', source)
    used = {word for line in lines for word in re.findall(r'"([a-z_]+)"', line)}
    options = next(e["options"] for e in _HA_ENTITIES if e["object_id"] == "status")
    assert {"alignment_failed", "inference_failed", "ok", "warning", "waiting"} <= used <= set(options)


# Ids of existing installs: changing one orphans the entity and its history.
KNOWN_IDS = {
    "sensor": "water_usage water_usage_raw min_confidence status consecutive_rejections pipeline_status "
    "consecutive_alignment_failures unlabeled_digits unlabeled_arrows training_digits training_arrows "
    "last_rejected_value last_rejected_reason average_rate last_update inference_duration processing_duration "
    "active_digits_model active_arrows_model",
    "binary_sensor": "leak_warning mqtt_connected processing",
}


def test_default_ids_are_unchanged_and_device_id_replaces_them(client):
    publisher = make_publisher()
    publisher.start()
    publisher.publish_discovery()
    configs = discovery(client)
    for component, ids in KNOWN_IDS.items():
        for object_id in ids.split():
            payload = configs[f"homeassistant/{component}/watermeter_ai/{object_id}/config"]
            assert payload["unique_id"] == f"watermeter_ai_{object_id}"
            assert payload["device"]["identifiers"] == ["watermeter_ai"]

    client.reset_mock()
    publisher.config["homeassistant"]["device_id"] = "garden"
    publisher.publish_discovery()
    assert "watermeter_ai" not in json.dumps(published(client))
    assert all("/garden/" in t and p["unique_id"].startswith("garden_") for t, p in discovery(client).items())


def test_state_makes_no_claim_about_the_connection(client):
    import asyncio

    publisher = make_publisher()
    publisher._rate_tracker.average_rate_per_hour = None
    publisher.start()
    asyncio.run(publisher.publish_to_mqtt(1.0, [], {}))
    assert "mqtt_connected" not in json.loads(published(client)[0][1])
