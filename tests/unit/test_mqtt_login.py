"""The connection test proves the login, and the service says why it is not connected: real paho client, small servers."""

import asyncio
import socket
import threading
import time

import paho.mqtt.client as paho
import pytest

from tests.unit.test_mqtt_reconnect import (  # noqa: F401
    Broker,
    broker,
    connected,
    make_publisher,
    real_client,
    wait_for,
)
from tests.unit.test_reading_view import make_state, view, words
from watermeter import mqtt_login
from watermeter.routes import mqtt as mqtt_route

RealClient = paho.Client
WEB_ANSWER = (
    b"HTTP/1.1 400 Bad Request\r\nServer: web\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n" + b"x" * 300
)
SECRETS = ("meter-user", "secret-value")


@pytest.fixture
def server():
    """Starts a server that answers every connection with some bytes and closes it, or stays silent (None)."""
    listeners = []

    def start(answer):
        listener = socket.create_server(("127.0.0.1", 0))
        listeners.append(listener)

        def serve():
            held = []
            while True:
                try:
                    connection = listener.accept()[0]
                    connection.recv(1000)
                    if answer is None:
                        held.append(connection)
                        continue
                    connection.sendall(answer)
                    connection.close()
                except OSError:
                    return

        threading.Thread(target=serve, daemon=True).start()
        return listener.getsockname()[1]

    yield start
    for listener in listeners:
        listener.close()


def log_in(port, username="", timeout=5.0):
    client = RealClient(callback_api_version=paho.CallbackAPIVersion.VERSION2, client_id="t")
    if username:
        client.username_pw_set(username, "secret-value")
    return mqtt_login.log_in(client, "127.0.0.1", port, timeout)


# ----- One attempt -----


@pytest.mark.parametrize(
    "answer, username, text",
    [
        (0, "meter-user", None),
        (5, "meter-user", "refused the login. Check the user name and the password"),
        (4, "meter-user", "refused the login. Check the user name and the password"),
        (5, "", "needs a login"),
        (2, "", "client ID"),
        (3, "", "not available"),
        (1, "", "version"),
    ],
)
def test_answer_of_the_broker(answer, username, text):
    broker = Broker(answer=answer)  # noqa: F811
    try:
        problem = log_in(broker.port, username)
        assert problem is None if text is None else text in problem
        assert not any(secret in (problem or "") for secret in SECRETS)
        if answer != 1:  # paho itself tries again with the older version
            assert len(broker.connections) == 1, "one press is one attempt"
    finally:
        broker.close()


@pytest.mark.parametrize("answer", [WEB_ANSWER, b"", b"SSH-2.0-OpenSSH_9\r\n"])
def test_something_else_answers(server, answer):
    assert "not an MQTT broker" in log_in(server(answer), "meter-user", timeout=1)


def test_silence_ends_with_the_time_limit(server):
    begin = time.monotonic()
    assert "did not answer the login" in log_in(server(None), timeout=0.3)
    assert time.monotonic() - begin < 2


def test_nobody_listens(server):
    port = server(b"")
    free = socket.create_server(("127.0.0.1", 0))
    closed = free.getsockname()[1]
    free.close()
    assert port != closed
    with pytest.raises(ConnectionRefusedError):
        log_in(closed)


# ----- The route -----


@pytest.fixture
def press(test_client, tmp_path, monkeypatch):
    """Tests the saved broker, which may be on this host."""
    monkeypatch.setattr(mqtt_route, "mqtt_client_class", RealClient)
    monkeypatch.setattr(mqtt_login, "ANSWER_TIMEOUT_S", 0.5)

    def run(port, **login):
        (tmp_path / "config.yaml").write_text(f"mqtt:\n  broker: 127.0.0.1\n  port: {port}\n")
        monkeypatch.chdir(tmp_path)
        return test_client.post("/api/mqtt/test", json={"broker": "127.0.0.1", "port": port, **login}).json()

    return run


def test_button_reports_a_refused_login(press):
    broker = Broker(answer=5)  # noqa: F811
    try:
        answer = press(broker.port, username="meter-user", password="secret-value")
        assert answer["success"] is False and "refused the login" in answer["message"]
        assert not any(secret in str(answer) for secret in SECRETS)
        assert "needs a login" in press(broker.port)["message"]
        broker.answer = 0
        assert press(broker.port, username="meter-user", password="secret-value")["success"] is True
    finally:
        broker.close()


def test_button_reports_other_servers(press, server):
    for answer, text in ((WEB_ANSWER, "not an MQTT broker"), (None, "did not answer")):
        result = press(server(answer))
        assert result["success"] is False and text in result["message"]


def test_event_loop_goes_on_during_the_test(server, tmp_path, monkeypatch):
    port = server(None)
    monkeypatch.setattr(mqtt_route, "mqtt_client_class", RealClient)
    monkeypatch.setattr(mqtt_login, "ANSWER_TIMEOUT_S", 0.5)
    (tmp_path / "config.yaml").write_text(f"mqtt:\n  broker: 127.0.0.1\n  port: {port}\n")
    monkeypatch.chdir(tmp_path)

    class Request:
        async def json(self):
            return {"broker": "127.0.0.1", "port": port}

    async def scenario():
        task = asyncio.create_task(mqtt_route.test_mqtt_connection(Request()))
        longest, last = 0.0, time.monotonic()
        while not task.done():
            await asyncio.sleep(0.01)
            longest, last = max(longest, time.monotonic() - last), time.monotonic()
        assert longest < 0.25
        return task.result()

    assert b"did not answer" in asyncio.run(scenario()).body


# ----- The service -----


def test_service_names_a_refusal_until_the_login_works(make_publisher):  # noqa: F811
    broker = Broker(answer=5)  # noqa: F811
    try:
        publisher = make_publisher(broker.port, username="meter-user", password="secret-value")
        assert publisher.connection_problem is None
        publisher.start()
        wait_for(lambda: publisher.connection_problem)
        for number in (2, 3):  # the disconnect that follows does not replace it
            wait_for(lambda: len(broker.connections) >= number)
            assert "refused the login" in publisher.connection_problem
        assert not any(secret in publisher.connection_problem for secret in SECRETS)
        broker.answer = 0
        wait_for(lambda: publisher.mqtt_client.is_connected() and publisher.connection_problem is None)
    finally:
        broker.close()


def test_service_names_a_lost_broker(broker, make_publisher):  # noqa: F811
    publisher = make_publisher(broker.port)
    publisher.start()
    connection = connected(broker)
    broker.listener.shutdown(socket.SHUT_RDWR)
    broker.close()
    connection.drop()
    wait_for(lambda: publisher.connection_problem and "nswer" in publisher.connection_problem)
    assert "login" not in publisher.connection_problem


def test_service_names_a_web_server(server, make_publisher):  # noqa: F811
    publisher = make_publisher(server(WEB_ANSWER))
    publisher.start()
    wait_for(lambda: publisher.connection_problem)
    assert "not an MQTT broker" in publisher.connection_problem


@pytest.mark.parametrize(
    "settings, text",
    [
        ({"broker": ""}, "No MQTT broker"),
        ({"username": "meter-user\ud800", "password": "secret-value"}, "invalid characters"),
        ({"port": 70000}, "address"),
        ({"broker": "mqtt://meter-user:secret-value@" + "x" * 70}, "address"),
    ],
)
def test_settings_that_cannot_be_used(make_publisher, settings, text):  # noqa: F811
    publisher = make_publisher(1, **settings)
    publisher.start()
    assert text in publisher.connection_problem
    assert not any(secret in publisher.connection_problem for secret in SECRETS)


def test_address_with_a_login_is_not_shown(make_publisher, monkeypatch):  # noqa: F811
    def unknown(address, *args, **kwargs):
        raise socket.gaierror(-2, f"Name or service not known: {address}")

    monkeypatch.setattr(socket, "create_connection", unknown)
    publisher = make_publisher(1883, broker="mqtt://meter-user:secret-value@host")
    publisher.start()
    wait_for(lambda: publisher.connection_problem)
    assert "address of the MQTT broker" in publisher.connection_problem
    assert not any(secret in publisher.connection_problem for secret in SECRETS)


# ----- Where it is shown -----


def test_home_names_the_reason():
    status = view(make_state(), connected=False, mqtt_problem="The broker refused the login.").status
    assert status.title == "MQTT is not connected" and status.text.startswith("The broker refused the login. The value")
    assert "refused" not in words(view(make_state(), mqtt_problem="The broker refused the login.").status)


def test_mqtt_step_gets_the_state(test_client, mock_service, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text("mqtt:\n  broker: b\n")
    state = {"connected": False, "problem": "The broker refused the login."}
    mock_service.mqtt_connection.return_value = state
    assert test_client.get("/api/mqtt/config").json()["connection"] == state
