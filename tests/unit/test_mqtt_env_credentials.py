"""MQTT credentials from the environment: locked to the saved broker, and only MQTT_ variables (secret-protection)."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

import watermeter.routes.mqtt as mqtt_module
from watermeter.config_utils import SECRET_PLACEHOLDER as P

SHIPPED = (Path(__file__).resolve().parents[2] / "config.yaml").read_text()
REFERENCE = "${MQTT_BROKER_PW}"
HINT = "config.yaml on the host"


def config(password="typed", broker="broker.example", port=1883, username="meter"):
    return (
        "images: {digits: [], arrows: []}\n"
        f"mqtt:\n  broker: {broker}\n  port: {port}\n  username: {username}\n  password: {password}\n"
        "inference: {}\n"
    )


@pytest.fixture
def save(test_client, mock_service, tmp_path):
    """Write a stored config, then save changes with one of the two routes. Checks that a refusal writes nothing."""
    path = tmp_path / "config.yaml"
    mock_service.reload_config.return_value = {}

    def run(route, stored, broker="broker.example", port=1883, password=None, username="meter", text=None):
        if stored is not None:
            path.write_text(stored)
        before = path.read_text()
        mock_service.reload_config.reset_mock()
        if route == "form":
            mqtt = {"broker": broker, "port": port, "username": username}
            mqtt.update({} if password is None else {"password": password})
            response = test_client.post("/api/mqtt/config", json={"mqtt": mqtt})
        else:
            if text is None:
                old = (yaml.safe_load(before) or {}).get("mqtt", {}).get("password") or "''"
                shown = old if "${" in str(old) or old == "''" else P
                text = config(shown if password is None else password, broker, port, username)
            response = test_client.post("/api/config/save", json={"content": text})
        if response.status_code == 200:
            mock_service.reload_config.assert_called_once()
        else:
            assert path.read_text() == before
            mock_service.reload_config.assert_not_called()
        return response

    run.path = path
    return run


@pytest.fixture
def env_password(monkeypatch):
    monkeypatch.setenv("MQTT_PASSWORD", "from-the-environment")


both_routes = pytest.mark.parametrize("route", ["form", "editor"])
OTHER_BROKERS = [
    {"broker": "evil.example"},
    {"port": 1884},
    {"broker": '""'},
    {"broker": "192.168.x.x"},
]


@both_routes
class TestBrokerLock:
    @pytest.mark.parametrize("change", OTHER_BROKERS)
    @pytest.mark.parametrize("password", [None, "new"])
    def test_mqtt_password_locks_the_broker(self, save, env_password, route, change, password):
        """The variable overrides the config, so a typed password makes no difference. No detour over an empty one."""
        response = save(route, config(), password=password, **change)
        assert response.status_code == 400
        assert HINT in response.json()["message"]
        assert "MQTT_PASSWORD" in response.json()["message"]
        assert not response.json().get("password_required")

    def test_other_settings_can_be_saved(self, save, env_password, route):
        """Also a new password, and the same broker in another notation."""
        assert save(route, config(), username="other").status_code == 200
        assert save(route, config(), password="new").status_code == 200
        assert save(route, config(), broker="Broker.Example").status_code == 200

    @pytest.mark.parametrize("change", OTHER_BROKERS)
    @pytest.mark.parametrize("reference", [REFERENCE, "x${MQTT_BROKER_PW}"])
    def test_reference_locks_the_broker(self, save, route, change, reference):
        """Kept, and newly entered together with the broker."""
        response = save(route, config(reference), password=reference, **change)
        assert response.status_code == 400 and HINT in response.json()["message"]
        response = save(route, config(), password=reference, **change)
        assert response.status_code == 400 and HINT in response.json()["message"]
        if route == "form":
            assert save(route, config(reference), **change).status_code == 400

    def test_typed_password_replaces_the_reference(self, save, route):
        """Then no environment value goes to the new broker."""
        assert save(route, config(REFERENCE), broker="new.example", password="typed").status_code == 200
        assert yaml.safe_load(save.path.read_text())["mqtt"]["broker"] == "new.example"

    def test_without_environment_credentials(self, save, route, monkeypatch):
        """An empty variable does not count: the service ignores it too."""
        monkeypatch.setenv("MQTT_PASSWORD", "")
        assert save(route, config(), broker="new.example", password="typed").status_code == 200

    @pytest.mark.parametrize("mqtt", ["  broker: 192.168.x.x\n", "  broker: ''\n", "  broker:\n", "  port: 1883\n"])
    def test_no_saved_broker(self, save, env_password, route, mqtt):
        """First setup. Afterwards the lock applies."""
        stored = f"images: {{digits: [], arrows: []}}\nmqtt:\n{mqtt}inference: {{}}\n"
        assert save(route, stored, broker="first.example").status_code == 200
        assert save(route, None, broker="second.example").status_code == 400


class TestFirstSetup:
    @pytest.mark.parametrize("password", [None, "${MQTT_PASSWORD}"])
    def test_shipped_config_through_the_form(self, save, env_password, password):
        """The form sends the shipped values back with the broker."""
        assert save("form", SHIPPED, broker="first.example", password=password).status_code == 200
        assert save("form", None, broker="second.example").status_code == 400

    def test_shipped_config_through_the_editor(self, save, env_password):
        """Only the broker line changes."""
        text = SHIPPED.replace('broker: "192.168.x.x"', "broker: first.example")
        camera = "http://cam.example/i"
        text = "\n".join(f'  src: "{camera}"' if line.startswith("  src:") else line for line in text.split("\n"))
        assert yaml.safe_load(text)["mqtt"]["broker"] == "first.example"
        assert save("editor", SHIPPED, text=text).status_code == 200
        assert save("editor", None, text=text.replace("first.example", "second.example")).status_code == 400

    def test_missing_mqtt_section(self, save, env_password):
        assert save("form", "images: {}\n", broker="first.example").status_code == 200


class TestDetours:
    """Ways to another broker that do not look like a change."""

    @pytest.mark.parametrize(
        "mqtt",
        [
            "",
            "mqtt:\n",
            "mqtt: {port: 1883}\n",
            "mqtt:\n  <<: {broker: evil.example}\n  port: 1883\n",
            "base: &b {broker: evil.example}\nmqtt:\n  <<: *b\n  port: 1883\n",
            "mqtt: {broker: broker.example}\nmqtt: {broker: evil.example}\n",
        ],
    )
    def test_section_changes(self, save, env_password, mqtt):
        text = "images: {digits: [], arrows: []}\n" + mqtt + "inference: {}\n"
        assert save("editor", config(), text=text).status_code == 400

    @pytest.mark.parametrize("password", [P, "typed"])
    def test_port_is_compared_as_the_service_reads_it(self, save, password):
        """03533 is 3533 for ruamel and 1883 for PyYAML."""
        response = save("editor", config("stored", port=3533), port="03533", password=password)
        assert response.status_code == (400 if password == P else 200)
        assert save("editor", config(REFERENCE, port=3533), port="03533", password=REFERENCE).status_code == 400

    def test_unreadable_config(self, save, env_password):
        """The broker cannot be compared, so it counts as changed."""
        for stored in ("mqtt: [\n", "mqtt: {port: !!int x}\n"):
            response = save("editor", stored, text=config("typed", broker="evil.example"))
            assert response.status_code == 400 and HINT in response.json()["message"]

    def test_unreadable_config_with_a_typed_password(self, save):
        """Without environment credentials the editor can still repair it."""
        assert save("editor", "mqtt: [\n", text=config("typed")).status_code == 200
        assert save("editor", "mqtt: [\n", text=config(REFERENCE)).status_code == 400

    def test_unknown_tag_in_the_saved_config(self, save):
        """Readable by the editor but not by the service: it can be repaired, but not with an environment password."""
        stored = config() + "x: !foo bar\n"
        assert save("editor", stored, text=config("typed")).status_code == 200
        assert save("editor", stored, text=config(REFERENCE)).status_code == 400

    @pytest.mark.parametrize("extra", ["x: !foo bar\n", "x: !foo {a: 1}\n"])
    def test_a_config_the_service_cannot_read_is_not_written(self, save, extra):
        """It would stop the next start, and count as unreadable from then on."""
        response = save("editor", config(), text=config(P) + extra)
        assert response.status_code == 400
        assert "cannot be read" in response.json()["message"]

    def test_merge_key_through_the_form(self, test_client, save, env_password):
        """Keys come from the request, so this one can be anything."""
        save.path.write_text(config().replace("  broker: broker.example\n", ""))
        body = {"mqtt": {"<<": {"broker": "first.example"}}}
        test_client.post("/api/mqtt/config", json=body)
        body["mqtt"]["<<"]["broker"] = "second.example"
        test_client.post("/api/mqtt/config", json=body)
        assert "second.example" not in str(yaml.safe_load(save.path.read_text())["mqtt"].get("broker"))


NAMES = ["${HF_TOKEN}", "x${WATERMETER_ADMIN_PASSWORD}", "${MQTT_USER}${HF_TOKEN}", "${mqtt_user}", "${XMQTT_A}"]


class TestVariableNames:
    @both_routes
    @pytest.mark.parametrize("name", NAMES)
    @pytest.mark.parametrize("field", ["username", "password"])
    def test_save(self, save, route, name, field):
        response = save(route, config(), **{field: name})
        assert response.status_code == 400
        assert "start with MQTT_" in response.json()["message"]

    @both_routes
    @pytest.mark.parametrize("field", ["username", "password"])
    def test_mqtt_names(self, save, route, field):
        assert save(route, config(), **{field: "${MQTT_ANY}"}).status_code == 200

    @pytest.mark.parametrize("password", ["${BROKER_PW}", "x${BROKER_PW}"])
    def test_hand_edited_config(self, test_client, save, password):
        """It is shown and other pages save, but these routes ask to rename the variable, also for other settings."""
        for route in ("form", "editor"):
            response = save(route, config(password), username="new", password=None if route == "form" else password)
            assert response.status_code == 400
            assert "start with MQTT_" in response.json()["message"]
        assert test_client.get("/api/config").status_code == 200
        assert test_client.get("/api/mqtt/config").status_code == 200
        assert test_client.post("/api/config/arrows-mode", json={"mode": "opencv"}).status_code == 200

    @pytest.mark.parametrize("name", NAMES)
    def test_connection_test(self, test_client, save, monkeypatch, name):
        """Refused although it is saved for this broker."""
        client = MagicMock()
        monkeypatch.setattr(mqtt_module, "mqtt_client_class", MagicMock(return_value=client))
        for field in ("username", "password"):
            save.path.write_text(config(**{field: f"'{name}'"}))
            body = {"broker": "broker.example", "port": 1883, "username": "meter", field: name}
            response = test_client.post("/api/mqtt/test", json=body)
            assert response.status_code == 400
            assert "start with MQTT_" in response.json()["message"]
        client.connect.assert_not_called()


class TestLockedForm:
    """What the form needs to show the lock."""

    def lock(self, test_client, save, text):
        save.path.write_text(text)
        return test_client.get("/api/mqtt/config").json()["broker_lock"]

    def test_lock_state(self, test_client, save):
        assert self.lock(test_client, save, config()) is None
        assert self.lock(test_client, save, config(REFERENCE)) == "reference"
        assert self.lock(test_client, save, config("x" + REFERENCE)) == "reference"
        assert self.lock(test_client, save, config(REFERENCE, broker="192.168.x.x")) is None

    def test_lock_state_with_the_variable(self, test_client, save, env_password):
        assert self.lock(test_client, save, config()) == "environment"
        assert self.lock(test_client, save, config(REFERENCE)) == "environment"
        assert self.lock(test_client, save, SHIPPED) is None
        assert "from-the-environment" not in test_client.get("/api/mqtt/config").text
