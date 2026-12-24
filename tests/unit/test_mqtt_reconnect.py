"""Connection to the broker: the real paho client against a minimal broker on the loopback interface."""

import asyncio
import json
import logging
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import paho.mqtt.client
import pytest
import yaml

from watermeter import mqtt_publisher
from watermeter.health import HealthResult
from watermeter.meter_state import MeterState
from watermeter.mqtt_publisher import _HA_ENTITIES, MqttPublisher
from watermeter.watermeter_service import WatermeterService

RealClient = paho.mqtt.client.Client  # conftest replaces it in every test
ROOT = Path(__file__).resolve().parents[2]
STATE = "water/state"
HEALTH = HealthResult(False, "ok", "Fine.", "", "2026-11-05T12:00:00+01:00", 60)
CONNECT, PUBLISH, SUBSCRIBE, DISCONNECT = 1, 3, 8, 14


class Connection:
    def __init__(self, sock):
        self.sock = sock
        self.packets = []

    def of_type(self, kind):
        return [p for p in list(self.packets) if p[0] >> 4 == kind]

    def published(self, topic=None):
        """(topic, payload) of every message, in order."""
        messages = []
        for flags, body in self.of_type(PUBLISH):
            end = 2 + int.from_bytes(body[:2], "big")
            payload = body[end + 2 :] if flags & 6 else body[end:]
            messages.append((body[2:end].decode(), payload.decode()))
        return [m for m in messages if topic in (None, m[0])]

    def send(self, topic, payload):
        body = len(topic).to_bytes(2, "big") + topic.encode() + payload
        self.sock.sendall(bytes([PUBLISH << 4, len(body)]) + body)

    def drop(self):
        self.sock.shutdown(socket.SHUT_RDWR)


class Broker:
    """Answers CONNECT with `answer` and acknowledges nothing else."""

    def __init__(self, answer=0, port=0):
        self.answer = answer
        self.connections = []
        self.listener = socket.create_server(("127.0.0.1", port))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                connection = Connection(self.listener.accept()[0])
            except OSError:
                return
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        stream = connection.sock.makefile("rb")
        try:
            while head := stream.read(1):
                length = shift = 0
                while True:
                    byte = stream.read(1)[0]
                    length |= (byte & 127) << shift
                    shift += 7
                    if byte < 128:
                        break
                connection.packets.append((head[0], stream.read(length)))
                if head[0] >> 4 == CONNECT:
                    self.connections.append(connection)  # not before: port scanners on the host connect too
                    connection.sock.sendall(bytes([0x20, 2, 0, self.answer]))
                    if self.answer:
                        break
        except (OSError, IndexError):
            pass
        connection.sock.close()

    def close(self):
        self.listener.close()
        for connection in self.connections:
            connection.sock.close()


def wait_for(condition, seconds=10):
    pause = threading.Event()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := condition():
            return value
        pause.wait(0.005)
    raise AssertionError("condition not met in time")


@pytest.fixture(autouse=True)
def real_client(monkeypatch):
    monkeypatch.setattr(paho.mqtt.client, "Client", RealClient)
    monkeypatch.setattr(mqtt_publisher, "RECONNECT_MIN_S", 0.02, raising=False)
    monkeypatch.setattr(mqtt_publisher, "RECONNECT_MAX_S", 0.16, raising=False)
    monkeypatch.setattr(mqtt_publisher, "STOP_TIMEOUT_S", 0.1)  # this broker never acknowledges "offline"


@pytest.fixture
def broker():
    broker = Broker()
    yield broker
    broker.close()


@pytest.fixture
def make_publisher():
    publishers = []

    def make(broker_port, **mqtt):
        config = {
            "mqtt": {
                "broker": "127.0.0.1",
                "port": broker_port,
                "client_id": "test",
                "keepalive": 60,
                "trigger_topic": "trigger",
                "trigger_payload": "go",
                "reset_topic": "reset",
                **mqtt,
            },
            "trigger": {"mode": "mqtt"},
            "homeassistant": {
                "discovery_prefix": "homeassistant",
                "publish_topic": STATE,
                "device": {"name": "n", "manufacturer": "m", "model": "x"},
            },
            "low_confidence": {"save_path": "/nonexistent"},
        }
        confirmation = MagicMock(_pending_confirmation=None)
        confirmation.get_config.side_effect = lambda: {
            "enabled": False,
            "response_topic": "response",
            **publisher.config.get("confirmation", {}),
        }
        publisher = MqttPublisher(
            config,
            MeterState(ha_publish_enabled=True),
            SimpleNamespace(average_rate_per_hour=None),
            confirmation,
            MagicMock(),
            MagicMock(),
            get_health_fn=lambda: HEALTH,
        )
        publishers.append(publisher)
        return publisher

    yield make
    for publisher in publishers:
        publisher.stop()


def publish(publisher, value):
    asyncio.run(publisher.publish_to_mqtt(value, [], {}))


def announced(connection):
    """True once everything that follows a connect has arrived."""
    return connection.published(f"{STATE}/training_stats")


def connected(broker, number=1):
    wait_for(lambda: len(broker.connections) >= number and announced(broker.connections[number - 1]))
    return broker.connections[number - 1]


@pytest.fixture
def blocked_connect(monkeypatch):
    """Connection attempts hang, like a slow name lookup, until the event is set."""
    connect = socket.create_connection
    blocked = SimpleNamespace(entered=threading.Event(), release=threading.Event())

    def slow(*args, **kwargs):
        blocked.entered.set()
        blocked.release.wait(20)
        return connect(*args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", slow)
    yield blocked
    blocked.release.set()


def test_start_does_not_wait_for_the_broker(broker, make_publisher, blocked_connect):
    publisher = make_publisher(broker.port)
    starter = threading.Thread(target=publisher.start, daemon=True)
    starter.start()
    starter.join(5)
    assert not starter.is_alive()
    assert publisher.mqtt_client.is_connected() is False
    blocked_connect.release.set()
    connected(broker)


def test_broker_offline_at_start(make_publisher, caplog):
    placeholder = socket.create_server(("127.0.0.1", 0))
    port = placeholder.getsockname()[1]
    placeholder.close()
    publisher = make_publisher(port)
    publisher.start()
    wait_for(lambda: "not reachable" in caplog.text)
    assert "refused" in caplog.text  # names the reason
    publish(publisher, 12.5)
    broker = Broker(port=port)
    try:
        states = connected(broker).published(STATE)
        assert [json.loads(p)["water_usage"] for _, p in states] == [12.5]
    finally:
        broker.close()


def test_lost_connections_are_replaced_one_at_a_time(broker, make_publisher):
    publisher = make_publisher(broker.port)
    publisher.start()
    connected(broker)
    threads = threading.active_count()
    for number in range(2, 7):
        broker.connections[-1].drop()
        connected(broker, number)
        assert threading.active_count() <= threads + 1  # the fake broker may still end its old thread
    assert len(broker.connections) == 6
    assert not hasattr(publisher, "_reconnect_loop")


def test_everything_is_sent_again_after_each_connect(broker, make_publisher):
    publisher = make_publisher(broker.port)
    publisher.start()
    connected(broker)
    publish(publisher, 7.25)
    wait_for(lambda: broker.connections[0].published(STATE))
    sent = broker.connections[0].published(STATE)
    for number in (2, 3):
        broker.connections[-1].drop()
        connection = connected(broker, number)
        topics = [t for t, _ in connection.published()]
        assert len([t for t in topics if t.endswith("/config")]) == len(_HA_ENTITIES)
        assert connection.published(STATE) == sent  # unchanged, with the time of the reading
        assert connection.published(f"{STATE}/availability") == [(f"{STATE}/availability", "online")]
        order = [topics.index(t) for t in (STATE, f"{STATE}/health", f"{STATE}/availability")]
        assert order == sorted(order)
        subscribed = b"".join(body for _, body in connection.of_type(SUBSCRIBE))
        assert all(t in subscribed for t in (b"trigger", b"reset", b"homeassistant/status"))


def test_old_values_are_not_repeated_after_a_reconnect(broker, make_publisher):
    """Paho repeats unacknowledged messages after on_connect, so they would overwrite the current state."""
    publisher = make_publisher(broker.port)
    publisher.start()
    first = connected(broker)
    publish(publisher, 1.0)
    wait_for(lambda: first.published(STATE))
    first.drop()
    publish(publisher, 2.0)  # lost with the connection, or sent on the next one
    second = connected(broker, 2)
    publish(publisher, 3.0)
    wait_for(lambda: "3.0" in str(second.published(STATE)))
    values = [json.loads(p)["water_usage"] for _, p in second.published(STATE)]
    assert 1.0 not in values and values[-1] == 3.0
    assert len(second.published(f"{STATE}/health")) == 1


def test_announcement_runs_on_the_event_loop(broker, make_publisher):
    publisher = make_publisher(broker.port)
    seen = []
    publisher._get_health_fn = lambda: seen.append(threading.current_thread()) or HEALTH

    async def scenario():
        publisher.start()
        await asyncio.to_thread(connected, broker)

    asyncio.run(scenario())
    assert seen == [threading.current_thread()]


def test_stop_during_a_connection_attempt(broker, make_publisher, blocked_connect):
    """The old client must not appear later and throw out its successor with the same client id."""
    publisher = make_publisher(broker.port)
    publisher.start()
    assert blocked_connect.entered.wait(5)
    old = publisher.mqtt_client
    stopper = threading.Thread(target=publisher.stop, daemon=True)
    stopper.start()
    stopper.join(5)
    assert not stopper.is_alive()
    publisher.start()
    blocked_connect.release.set()
    wait_for(lambda: any(announced(c) for c in broker.connections))
    wait_for(lambda: old._thread is None)
    assert sum(len(c.of_type(CONNECT)) for c in broker.connections) == 1
    assert publisher.mqtt_client.is_connected()


def test_refused_login_is_visible_and_slows_down(make_publisher, caplog):
    broker = Broker(answer=5)
    try:
        publisher = make_publisher(broker.port, username="u", password="secret-value")
        publisher.start()
        wait_for(lambda: len(broker.connections) >= 3)
        assert publisher.mqtt_client._reconnect_delay >= 0.04  # grows although the TCP connection works
        assert "refused the login" in caplog.text and "Not authorized" in caplog.text
        assert "secret-value" not in caplog.text
        broker.answer = 0
        wait_for(lambda: publisher.mqtt_client.is_connected())
    finally:
        broker.close()


def test_a_broken_message_does_not_end_the_connection(broker, make_publisher, caplog):
    publisher = make_publisher(broker.port)
    publisher.loop = None
    publisher.start()
    connection = connected(broker)
    connection.send("trigger", b"\xff\xfe")
    connection.send("homeassistant/status", b"online")
    wait_for(lambda: len(connection.published(f"{STATE}/health")) == 2)
    assert len(broker.connections) == 1
    assert any(r.levelno == logging.ERROR for r in caplog.records)


@pytest.mark.parametrize("address", [{"broker": "a..b"}, {"port": 70000}, {"port": 0}])
def test_unusable_address_is_reported_and_can_be_corrected(broker, make_publisher, caplog, address):
    publisher = make_publisher(broker.port, **address)
    publisher.start()
    assert "address" in caplog.text
    assert publisher.mqtt_client.is_connected() is False
    publisher.stop()
    publisher.config["mqtt"].update(broker="127.0.0.1", port=broker.port)
    publisher.start()
    connected(broker)


def test_subscriptions_follow_the_configuration(broker, make_publisher):
    publisher = make_publisher(broker.port)
    publisher.start()
    connected(broker)
    client = publisher.mqtt_client = MagicMock(wraps=publisher.mqtt_client)
    publisher.config = {
        **publisher.config,
        "mqtt": {**publisher.config["mqtt"], "reset_topic": "reset2"},
        "confirmation": {"enabled": True},
    }
    publisher.update_subscriptions()
    publisher.update_subscriptions()  # nothing left to change
    assert sorted(c.args[0] for c in client.subscribe.call_args_list) == ["reset2", "response"]
    assert [c.args[0] for c in client.unsubscribe.call_args_list] == ["reset"]


@pytest.mark.parametrize("stage", ["placeholder", "no broker", "no section", "unreachable", "refused", "bad login"])
def test_login_never_appears_outside_the_login(make_publisher, caplog, stage):
    caplog.set_level(logging.DEBUG)
    login = {"username": "user-7391", "password": "pass-7391"}
    if stage == "bad login":
        login["password"] += "\udcff"  # undecodable byte in an environment variable
    broker = Broker(answer=5 if stage == "refused" else 0)
    try:
        address = {"placeholder": "192.168.x.x", "no broker": "", "unreachable": "7391..invalid"}.get(
            stage, "127.0.0.1"
        )
        publisher = make_publisher(broker.port, **login, broker=address)
        if stage == "no section":
            del publisher.config["mqtt"]
        publisher.start()
        if stage == "refused":
            wait_for(lambda: len(broker.connections) >= 2)
            broker.answer = 0
            wait_for(lambda: announced(broker.connections[-1]))
            sent = str(broker.connections[-1].published())
            assert "user-7391" not in sent and "pass-7391" not in sent
        else:
            assert any(r.levelno >= logging.WARNING and "MQTT" in r.message for r in caplog.records)
            assert publisher.mqtt_client.is_connected() is False
        publisher.stop()
    finally:
        broker.close()
    assert "user-7391" not in caplog.text and "pass-7391" not in caplog.text


@pytest.fixture
def service(tmp_path):
    config = yaml.safe_load((ROOT / "tests/fixtures/oneshot_config.yaml").read_text())
    config["persistence"] = {"enabled": True, "state_file": str(tmp_path / "state.json")}
    config["homeassistant"]["enabled"] = True
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config))
    service = WatermeterService(str(tmp_path / "config.yaml"))
    service.mqtt_client = MagicMock()
    service.mqtt_client.is_connected.return_value = False
    return service


def states(service):
    topic = service.config["homeassistant"]["publish_topic"]
    return [json.loads(c.args[1]) for c in service.mqtt_client.publish.call_args_list if c.args[0] == topic]


def test_manual_value_given_offline_replaces_the_older_state(service):
    asyncio.run(service.publish_to_mqtt(50.0, [], {}))
    assert asyncio.run(service.set_manual_value(20.0)) is False
    assert states(service) == []
    service.mqtt_client.is_connected.return_value = True
    service.on_mqtt_connect(service.mqtt_client, None, None, 0, None)
    assert [s["water_usage"] for s in states(service)] == [20.0]


def test_reset_forgets_the_last_state(service):
    asyncio.run(service.publish_to_mqtt(50.0, [], {}))
    asyncio.run(service.reset_previous_value())
    service.mqtt_client.is_connected.return_value = True
    service.on_mqtt_connect(service.mqtt_client, None, None, 0, None)
    assert states(service) == []


@pytest.mark.parametrize(
    "before", [None, {}, {"broker": "192.168.x.x", "port": 1883}, {"broker": "", "port": 1883}, {"broker": "a..b"}]
)
def test_first_broker_connects_without_a_restart(service, broker, before):
    """First setup: the service runs with the shipped config until the owner saves a broker."""
    service.mqtt_client = None
    service.config.pop("mqtt")
    if before is not None:
        service.config["mqtt"] = before
    service.start_mqtt()
    try:
        # Only the fields that the schema requires
        new = {**service.config, "mqtt": {"broker": "127.0.0.1", "port": broker.port}}
        assert service.reload_config(new)["mqtt_reconnected"] is True
        wait_for(lambda: service.mqtt_client.is_connected())
        assert len(broker.connections) == 1
    finally:
        service.stop_mqtt()
