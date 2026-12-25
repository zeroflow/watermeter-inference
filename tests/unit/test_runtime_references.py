"""References to environment variables in the running config (design D7, configuration-storage and secret-protection)."""

import asyncio
import json
import logging
from pathlib import Path
from unittest.mock import MagicMock

import paho.mqtt.client
import pytest
import yaml

import watermeter.watermeter_service as service_module
from tests.unit.test_mqtt_routes import accept_login
from watermeter import config_utils, oneshot
from watermeter.model_manager import ModelManager
from watermeter.watermeter_service import WatermeterService

ROOT = Path(__file__).resolve().parents[2]
USER, PASSWORD, TOKEN = "resolved-user", "resolved-password", "hf-token-value"
LOGIN = "  username: ${MQTT_USER}  # from the environment\n  password: ${MQTT_BROKER_PW}\n"


@pytest.fixture(autouse=True)
def variables(monkeypatch):
    monkeypatch.setenv("MQTT_USER", USER)
    monkeypatch.setenv("MQTT_BROKER_PW", PASSWORD)
    monkeypatch.setenv("HF_TOKEN", TOKEN)
    monkeypatch.setenv("BROKER_PW", "other-value")
    monkeypatch.delenv("MQTT_MISSING", raising=False)


def write(path, login=LOGIN):
    """The shipped config with a broker and a login."""
    config = (ROOT / "config.yaml").read_text()
    lines = [line for line in config.splitlines(True) if not line.strip().startswith(("username:", "password:"))]
    text = "".join(lines).replace("192.168.x.x", "broker.example").replace("\nmqtt:\n", "\nmqtt:\n" + login, 1)
    text = text.replace("/data/", f"{path.parent}/")
    assert yaml.safe_load(text)["mqtt"]["broker"] == "broker.example"
    path.write_text(text)
    return text


@pytest.fixture
def config_file(test_client, tmp_path):
    path = tmp_path / "config.yaml"
    write(path)
    return path


@pytest.fixture
def service(test_client, config_file, monkeypatch):
    """A real service behind the routes. The MQTT client is a mock."""
    level = logging.getLogger().level
    handlers = list(logging.getLogger().handlers)
    service = WatermeterService(str(config_file))
    monkeypatch.setattr(service_module, "get_inference_service", MagicMock())
    monkeypatch.setattr(service, "publish_training_stats", MagicMock())
    service_module.get_service.return_value = service
    yield service
    logging.getLogger().setLevel(level)
    logging.getLogger().handlers[:] = handlers


def login_of(client):
    return client.username_pw_set.call_args.args


class TestLoadRuntimeConfig:
    def test_mqtt_login_is_resolved_and_the_file_keeps_the_reference(self, tmp_path):
        text = write(tmp_path / "config.yaml")
        config = config_utils.load_runtime_config(tmp_path / "config.yaml")
        assert (config["mqtt"]["username"], config["mqtt"]["password"]) == (USER, PASSWORD)
        assert (tmp_path / "config.yaml").read_text() == text

    def test_no_other_field_is_resolved(self, tmp_path):
        """Other fields are shown on pages, in logs or on MQTT: ${HF_TOKEN} there must not reveal the variable."""
        config = yaml.safe_load(write(tmp_path / "config.yaml", ""))

        def poison(node):
            for key, value in list(node.items() if isinstance(node, dict) else enumerate(node)):
                if isinstance(value, (dict, list)):
                    poison(value)
                elif isinstance(value, str):
                    node[key] = "${HF_TOKEN}${MQTT_USER}"

        poison(config)
        config["logging"]["level"] = "INFO"  # no other text would be used
        (tmp_path / "config.yaml").write_text(yaml.safe_dump(config))
        assert config_utils.load_runtime_config(tmp_path / "config.yaml") == config

    @pytest.mark.parametrize("value", ["${BROKER_PW}", "${MQTT_USER}${BROKER_PW}", "${HF_TOKEN}"])
    def test_other_names_are_not_resolved(self, tmp_path, caplog, value):
        write(tmp_path / "config.yaml", f"  username: meter\n  password: {value}\n")
        config = config_utils.load_runtime_config(tmp_path / "config.yaml")
        assert config["mqtt"]["password"] == value
        name = "HF_TOKEN" if "HF" in value else "BROKER_PW"
        assert name in caplog.text and "start with MQTT_" in caplog.text
        assert "other-value" not in caplog.text and TOKEN not in caplog.text and USER not in caplog.text

    @pytest.mark.parametrize("value", [None, ""])
    def test_missing_variable_is_named(self, tmp_path, caplog, monkeypatch, value):
        """Compose passes an unset variable as empty."""
        if value is not None:
            monkeypatch.setenv("MQTT_MISSING", value)
        write(tmp_path / "config.yaml", "  username: ${MQTT_MISSING}\n  password: ${MQTT_BROKER_PW}\n")
        config = config_utils.load_runtime_config(tmp_path / "config.yaml")
        assert config["mqtt"]["username"] == ("${MQTT_MISSING}" if value is None else "")
        assert "MQTT_MISSING" in caplog.text and "username" in caplog.text
        assert "MQTT_BROKER_PW" not in caplog.text and PASSWORD not in caplog.text

    def test_no_warning_without_a_problem(self, tmp_path, caplog):
        write(tmp_path / "config.yaml")
        config_utils.load_runtime_config(tmp_path / "config.yaml")
        assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []

    def test_alias_of_the_section_keeps_the_reference(self, tmp_path):
        """A section that a page shows must not receive the value through an alias."""
        (tmp_path / "config.yaml").write_text(
            "mqtt: &m {broker: b, username: &u '${MQTT_USER}', password: '${MQTT_BROKER_PW}'}\n"
            "detection: *m\nhomeassistant: {device: {name: *u}}\n"
        )
        config = config_utils.load_runtime_config(tmp_path / "config.yaml")
        assert config["mqtt"]["password"] == PASSWORD
        shown = str([config["detection"], config["homeassistant"]])
        assert USER not in shown and PASSWORD not in shown

    def test_unreadable_file_does_not_quote_the_password(self, tmp_path):
        (tmp_path / "config.yaml").write_text("mqtt:\n  password: 'hidden-pw\n")
        with pytest.raises(ValueError) as error:
            config_utils.load_runtime_config(tmp_path / "config.yaml")
        assert "hidden-pw" not in str(error.value) and "line" in str(error.value)
        assert error.value.__suppress_context__


class TestService:
    def test_start_connects_with_the_values(self, service, config_file):
        text = config_file.read_text()
        service.start_mqtt()
        assert login_of(paho.mqtt.client.Client.return_value) == (USER, PASSWORD)
        assert config_file.read_text() == text

    def test_variables_keep_their_precedence(self, service, monkeypatch):
        monkeypatch.setenv("MQTT_USERNAME", "direct-user")
        monkeypatch.setenv("MQTT_PASSWORD", "direct-password")
        service.start_mqtt()
        assert login_of(paho.mqtt.client.Client.return_value) == ("direct-user", "direct-password")

    def every_save(self, test_client, monkeypatch, tmp_path):
        """One request for each route that saves and reloads."""
        import watermeter.routes.models as models_module

        folder = tmp_path / "models" / "digits" / "m1"
        folder.mkdir(parents=True)
        (folder / "m1.xml").write_text("<xml/>")
        manager = ModelManager(str(tmp_path / "models"))
        monkeypatch.setattr(models_module, "get_model_manager", lambda: manager)
        content = test_client.get("/api/config").json()["content"]
        mqtt = test_client.get("/api/mqtt/config").json()["mqtt"]
        yield test_client.post("/api/config/save", json={"content": content})
        yield test_client.post("/api/mqtt/config", json={"mqtt": mqtt, "trigger": {"cyclic_interval": 77}})
        yield test_client.post("/api/config/arrows-mode", json={"mode": "opencv"})
        yield test_client.post("/api/models/digits/m1/activate")
        yield test_client.post("/api/roi/rotation", json={"rotation": 3})
        yield test_client.post("/api/roi/fisheye", json={"fisheye_correction": 0.1})
        yield test_client.delete("/api/roi/fisheye")
        yield test_client.delete("/api/roi/rotation")
        yield test_client.delete("/api/roi/markers")
        yield test_client.delete("/api/roi/digits")
        yield test_client.delete("/api/roi/analogs")

    def test_every_reload_path(self, test_client, service, config_file, monkeypatch, tmp_path, caplog):
        """The value stays in the running config, the reference in the file, and nothing shows the value."""
        caplog.set_level(logging.DEBUG)
        for response in self.every_save(test_client, monkeypatch, tmp_path):
            url = response.request.url.path
            assert response.status_code == 200, (url, response.text)
            assert service.config["mqtt"]["username"] == USER, url
            assert service.config["mqtt"]["password"] == PASSWORD, url
            text = config_file.read_text()
            assert "username: ${MQTT_USER}  # from the environment" in text, url
            assert USER not in text and PASSWORD not in text, url
            assert USER not in response.text and PASSWORD not in response.text, url
        assert USER not in caplog.text and PASSWORD not in caplog.text
        assert yaml.safe_load(text)["trigger"]["cyclic_interval"] == 77

    def test_unrelated_save_does_not_reconnect(self, test_client, service):
        service.start_mqtt()
        client = paho.mqtt.client.Client
        client.reset_mock()
        assert test_client.post("/api/config/arrows-mode", json={"mode": "opencv"}).status_code == 200
        client.assert_not_called()

    def test_no_get_route_shows_a_value(self, test_client, service, monkeypatch):
        """Every GET route without a path parameter, whatever its status."""
        import watermeter.app as app_module

        service.start_mqtt()
        monkeypatch.setenv("MQTT_MISSING", "")
        paths = sorted(
            path for path, methods in app_module.app.openapi()["paths"].items() if "get" in methods and "{" not in path
        )
        assert "/api/config" in paths and "/api/mqtt/config" in paths and "/api/status" in paths
        for path in paths:
            text = test_client.get(path).text
            assert USER not in text and PASSWORD not in text and TOKEN not in text, path

    def test_mqtt_messages_and_state_do_not_contain_a_value(self, service, tmp_path):
        client = paho.mqtt.client.Client.return_value
        client.publish.return_value = MagicMock(rc=0)
        client.is_connected.return_value = True
        service.config["homeassistant"]["enabled"] = service.ha_publish_enabled = True
        service.start_mqtt()
        service._mqtt.on_connect(client, None, None, 0, None)
        sent = str(client.publish.call_args_list) + str(client.subscribe.call_args_list) + str(client.will_set.mock_calls)
        assert client.publish.called
        assert USER not in sent and PASSWORD not in sent
        assert USER not in json.dumps(service.current_state, default=str)

    @pytest.mark.parametrize(
        "field, body",
        [
            ("images.src", {"url": "http://cam.example/${HF_TOKEN}.jpg"}),
            ("topic", {"mqtt": {"trigger_topic": "${HF_TOKEN}"}, "homeassistant": {"publish_topic": "${HF_TOKEN}"}}),
        ],
    )
    def test_saved_reference_in_a_visible_field_stays_text(self, test_client, service, config_file, field, body):
        if field == "topic":
            assert test_client.post("/api/mqtt/config", json=body).status_code == 200
        else:
            content = yaml.safe_load(test_client.get("/api/config").json()["content"])
            content["images"]["src"] = body["url"]
            save = test_client.post("/api/config/save", json={"content": yaml.safe_dump(content)})
            assert save.status_code == 200, save.text
        assert TOKEN not in str(service.config)
        assert "${HF_TOKEN}" in str(service.config)


class TestMqttPage:
    def notes(self, test_client, path, login):
        write(path, login)
        return test_client.get("/api/mqtt/config").json()["login_notes"]

    def test_missing_variable(self, test_client, config_file):
        (note,) = self.notes(test_client, config_file, "  username: ${MQTT_MISSING}\n  password: ${MQTT_BROKER_PW}\n")
        assert "MQTT_MISSING" in note and "username" in note and "not set" in note

    def test_other_name(self, test_client, config_file):
        (note,) = self.notes(test_client, config_file, "  username: meter\n  password: ${BROKER_PW}\n")
        assert "BROKER_PW" in note and "password" in note and "start with MQTT_" in note
        assert "other-value" not in note

    def test_replaced_by_the_variable(self, test_client, config_file, monkeypatch):
        monkeypatch.setenv("MQTT_PASSWORD", "direct-password")
        (note,) = self.notes(test_client, config_file, "  username: meter\n  password: ${MQTT_MISSING}\n")
        assert "MQTT_MISSING" in note and "MQTT_PASSWORD is used instead" in note
        assert "direct-password" not in note

    @pytest.mark.parametrize("login", ["", LOGIN, "  username: meter\n  password: typed\n"])
    def test_nothing_to_say(self, test_client, config_file, login):
        assert self.notes(test_client, config_file, login) == []

    def test_connection_test_names_the_missing_variable(self, test_client, config_file, monkeypatch):
        import watermeter.routes.mqtt as mqtt_module

        client = MagicMock()
        accept_login(client)
        monkeypatch.setattr(mqtt_module, "mqtt_client_class", MagicMock(return_value=client))
        write(config_file, "  username: meter\n  password: ${MQTT_MISSING}\n")
        body = {"broker": "broker.example", "port": 1883, "username": "meter", "password": "${MQTT_MISSING}"}
        (warning,) = test_client.post("/api/mqtt/test", json=body).json()["warnings"]
        assert "MQTT_MISSING" in warning


def test_one_shot_uses_the_same_function(tmp_path, monkeypatch, caplog):
    write(tmp_path / "config.yaml", "  username: ${MQTT_USER}\n  password: ${MQTT_MISSING}\n")
    inference = MagicMock(models_loaded=False)
    monkeypatch.setattr(oneshot, "get_inference_service", lambda: inference)
    assert asyncio.run(oneshot.run_one_shot(str(tmp_path / "config.yaml"))) == 1
    assert inference.initialize.call_args.args[0]["mqtt"]["username"] == USER
    assert "MQTT_MISSING" in caplog.text
