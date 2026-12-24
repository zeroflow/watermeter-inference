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
            mqtt = {"broker": "" if broker == '""' else broker, "port": port, "username": username}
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

    @pytest.mark.parametrize("env", [None, "from-the-environment"])
    def test_removed_section_gets_the_instruction(self, save, monkeypatch, env):
        """Without the mqtt section the config is invalid anyway, but the user has to learn what to do instead."""
        if env:
            monkeypatch.setenv("MQTT_PASSWORD", env)
        text = "images: {digits: [], arrows: []}\ninference: {}\n"
        response = save("editor", config(), text=text)
        assert response.status_code == 400
        assert HINT in response.json()["message"]
        response = save("editor", "images: {}\n", text=text)  # no saved broker
        assert response.json()["message"] == "Invalid config: Missing required sections: mqtt"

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
        """On the first setup."""
        assert save(route, config("''", broker="192.168.x.x"), **{field: "${MQTT_ANY}"}).status_code == 200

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


FIELDS = pytest.mark.parametrize("field", ["username", "password"])


@both_routes
class TestReferencesAreKeptOnly:
    """Once a broker is saved. Otherwise it could be changed first, and the reference added in a second save."""

    @FIELDS
    def test_kept(self, save, route, field):
        stored = config(**{field: REFERENCE})
        assert save(route, stored, port=1883, **{field: REFERENCE}).status_code == 200
        assert yaml.safe_load(save.path.read_text())["mqtt"][field] == REFERENCE

    @FIELDS
    @pytest.mark.parametrize("old", ["typed", "''", "x${MQTT_BROKER_PW}", "${MQTT_OTHER}"])
    def test_added_or_changed(self, save, route, field, old):
        response = save(route, config(**{field: old}), **{field: REFERENCE})
        assert response.status_code == 400
        assert HINT in response.json()["message"]
        assert not response.json().get("password_required")

    def test_moved_to_the_other_field(self, save, route):
        """The reference is stored, but not there."""
        assert save(route, config(username=REFERENCE), username=REFERENCE, password=REFERENCE).status_code == 400
        assert save(route, config(REFERENCE), username=REFERENCE, password=REFERENCE).status_code == 400

    @FIELDS
    def test_replaced_by_a_value(self, save, route, field):
        assert save(route, config(**{field: REFERENCE}), **{field: "plain"}).status_code == 200
        assert save(route, None, **{field: REFERENCE}).status_code == 400

    @pytest.mark.parametrize("change", OTHER_BROKERS)
    def test_reference_in_the_username_locks_the_broker(self, save, route, change):
        """Whatever the password is."""
        for password in (None, "new"):
            response = save(route, config(username=REFERENCE), username=REFERENCE, password=password, **change)
            assert response.status_code == 400 and HINT in response.json()["message"]
        assert save(route, config(username=REFERENCE), username="plain", password="new", port=1884).status_code == 200

    @pytest.mark.parametrize("broker", ['""', "192.168.x.x"])
    def test_saved_broker_cannot_be_removed(self, save, route, broker):
        """The next save would count as the first setup, with a new reference and any broker."""
        response = save(route, config(), broker=broker, password="new")
        assert response.status_code == 400
        assert HINT in response.json()["message"]

    @FIELDS
    @pytest.mark.parametrize("value", [[REFERENCE], {"a": REFERENCE}, [], {}])
    def test_values_that_are_not_text(self, save, route, field, value):
        for stored in (config(), config(broker="192.168.x.x")):
            response = save(route, stored, **{field: value})
            assert response.status_code == 400
            assert "must be text" in response.json()["message"]


class TestOtherValues:
    def test_binary_password(self, save):
        """The bytes of ${MQTT_X}."""
        response = save("editor", config(), password="!!binary JHtNUVRUX1h9")
        assert response.status_code == 400 and "must be text" in response.json()["message"]

    def test_numbers_stay_allowed(self, save):
        assert save("editor", config("1234"), username="5678").status_code == 200

    def test_two_saves_and_a_test(self, test_client, save, monkeypatch):
        """The reported way to send an environment value to another broker."""
        client = MagicMock()
        monkeypatch.setattr(mqtt_module, "mqtt_client_class", MagicMock(return_value=client))
        monkeypatch.setenv("MQTT_X", "from-the-environment")
        assert save("form", config("'${MQTT_X}'"), broker="evil.example", password="typed").status_code == 200
        body = {"broker": "evil.example", "port": 1883, "username": "meter", "password": "${MQTT_X}"}
        for extra in ({"password": "${MQTT_X}"}, {"username": "${MQTT_X}"}, {"client_id": "${MQTT_X}"}):
            test_client.post("/api/mqtt/config", json={"mqtt": extra})
            for change in ({}, {"password": "typed", "username": "${MQTT_X}"}, {"username": ["${MQTT_X}"]}):
                assert test_client.post("/api/mqtt/test", json={**body, **change}).status_code == 400
        client.connect.assert_not_called()


class TestReferencesInTheConnectionTest:
    @pytest.fixture
    def client(self, monkeypatch):
        client = MagicMock()
        monkeypatch.setattr(mqtt_module, "mqtt_client_class", MagicMock(return_value=client))
        monkeypatch.setenv("MQTT_USER", "resolved-user")
        monkeypatch.setenv("MQTT_BROKER_PW", "resolved-password")
        return client

    def test_each_field_is_compared_with_itself(self, test_client, save, client):
        save.path.write_text(config(REFERENCE, username="${MQTT_USER}"))
        good = {"broker": "broker.example", "port": 1883, "username": "${MQTT_USER}", "password": REFERENCE}
        assert test_client.post("/api/mqtt/test", json=good).json()["success"] is True
        client.username_pw_set.assert_called_once_with("resolved-user", "resolved-password")
        client.reset_mock()
        for change in (
            {"username": REFERENCE},
            {"password": "${MQTT_USER}"},
            {"username": "x${MQTT_USER}"},
            {"broker": "evil.example", "password": "typed"},
        ):
            response = test_client.post("/api/mqtt/test", json={**good, **change})
            assert response.status_code == 400
            assert HINT in response.json()["message"]
        client.connect.assert_not_called()

    def test_success_does_not_promise_that_the_service_can_log_in(self, test_client, save, client, monkeypatch):
        """The service sends a reference as it is written, unless MQTT_USERNAME and MQTT_PASSWORD replace it."""
        save.path.write_text(config(REFERENCE, username="${MQTT_USER}"))
        body = {"broker": "broker.example", "port": 1883, "username": "${MQTT_USER}", "password": REFERENCE}

        answer = test_client.post("/api/mqtt/test", json=body).json()
        assert "cannot log in" in answer["message"]
        assert ["MQTT_USERNAME" in w for w in answer["warnings"]] == [True, False]
        assert ["MQTT_PASSWORD" in w for w in answer["warnings"]] == [False, True]
        assert "resolved-" not in str(answer)

        monkeypatch.setenv("MQTT_USERNAME", "resolved-user")
        monkeypatch.setenv("MQTT_PASSWORD", "resolved-password")
        assert test_client.post("/api/mqtt/test", json=body).json() == {
            "success": True,
            "message": "Connection successful",
        }

    def test_references_in_other_fields_do_not_count(self, test_client, save, client):
        save.path.write_text(config().replace("mqtt:\n", f"mqtt:\n  client_id: {REFERENCE}\n"))
        body = {"broker": "broker.example", "port": 1883, "username": "meter", "password": REFERENCE}
        assert test_client.post("/api/mqtt/test", json=body).status_code == 400
        client.connect.assert_not_called()

    @FIELDS
    @pytest.mark.parametrize("value", [[REFERENCE], {"a": REFERENCE}])
    def test_values_that_are_not_text(self, test_client, save, client, field, value):
        """Lists are resolved element by element."""
        save.path.write_text(config(REFERENCE, username=REFERENCE))
        body = {"broker": "broker.example", "port": 1883, "username": REFERENCE, field: value}
        response = test_client.post("/api/mqtt/test", json=body)
        assert response.status_code == 400 and "must be text" in response.json()["message"]
        client.connect.assert_not_called()


class TestLockedForm:
    """What the form needs to show the lock: where the environment comes in."""

    def lock(self, test_client, save, text):
        save.path.write_text(text)
        return test_client.get("/api/mqtt/config").json()["broker_lock"]

    def test_lock_state(self, test_client, save):
        assert self.lock(test_client, save, config()) == []
        assert self.lock(test_client, save, config(REFERENCE)) == ["password"]
        assert self.lock(test_client, save, config("x" + REFERENCE)) == ["password"]
        assert self.lock(test_client, save, config(username=REFERENCE)) == ["username"]
        assert self.lock(test_client, save, config(REFERENCE, username=REFERENCE)) == ["username", "password"]
        assert self.lock(test_client, save, config(REFERENCE, broker="192.168.x.x")) == []

    def test_lock_state_with_the_variable(self, test_client, save, env_password):
        assert self.lock(test_client, save, config()) == ["MQTT_PASSWORD"]
        assert self.lock(test_client, save, config(username=REFERENCE)) == ["MQTT_PASSWORD"]
        assert self.lock(test_client, save, SHIPPED) == []
        assert "from-the-environment" not in test_client.get("/api/mqtt/config").text
