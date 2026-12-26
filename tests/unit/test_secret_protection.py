"""Stored secrets are write-only: redact, restore, the routes that use them, and the log (secret-protection spec)."""

import asyncio
import json
import logging
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import yaml
from fastapi.templating import Jinja2Templates

import watermeter.routes.models as models_module
import watermeter.routes.mqtt as mqtt_module
import watermeter.routes.pages as pages_module
from tests.unit.reading_scenarios import bench
from tests.unit.test_mqtt_routes import accept_login
from tests.unit.test_url_guard import as_sent
from watermeter import config_utils
from watermeter.calibrated_arrows import analog_rois_from_config
from watermeter.config_utils import SECRET_PLACEHOLDER as P
from watermeter.config_utils import SecretError, mask_url, redact, redact_url, restore, restore_url
from watermeter.image_pipeline import ImagePipeline
from watermeter.model_manager import ModelManager
from watermeter.mqtt_publisher import MqttPublisher
from watermeter.url_guard import check_url, describe_fetch_error, fetch

PASSWORD = "Mqtt#Hidden:1"
CAM_USER = "camowner"
CAM_PASSWORD = "camhidden"
CAM_TOKEN = "tokhidden"
CAMERA = f"http://{CAM_USER}:{CAM_PASSWORD}@cam.example:8080/img.jpg?size=big&token={CAM_TOKEN}"
SECRETS = (PASSWORD, CAM_USER, CAM_PASSWORD, CAM_TOKEN)

CONFIG = f"""\
# top comment
images:
  src: "{CAMERA}"  # the camera
  digits: [digit_1]
  arrows: [analog_1]

mqtt:
  broker: broker.example  # the broker
  port: 1883
  username: meter
  password: '{PASSWORD}'  # quoted on purpose

# comment before trigger
trigger:
  mode: cyclic
  cyclic_interval: 300

inference:
  confidence_threshold: 0.6
"""


def assert_no_secret(text):
    for secret in SECRETS:
        assert secret not in text


def load(text):
    return config_utils.load_config_string(text)


@pytest.fixture
def config_file(test_client, mock_service, tmp_path):
    """config.yaml with secrets in the working directory of the test client."""
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG)
    mock_service.config = yaml.safe_load(CONFIG)
    mock_service.reload_config.return_value = {"config_updated": True, "mqtt_reconnected": False}
    return path


@pytest.fixture
def broker(monkeypatch):
    """The temporary client of the broker test."""
    client = MagicMock()
    accept_login(client)
    monkeypatch.setattr(mqtt_module, "mqtt_client_class", MagicMock(return_value=client))
    return client


class TestRedactAndRestore:
    def test_redact_hides_secrets_and_keeps_the_rest(self):
        """Only the secrets change, the comments stay and the argument is untouched."""
        config = load(CONFIG)
        text = config_utils.dump_config_string(redact(config))
        assert_no_secret(text)
        assert config["mqtt"]["password"] == PASSWORD
        for part in ("# top comment", "# the camera", "# quoted on purpose", "# comment before trigger", "size=big"):
            assert part in text

    def test_unchanged_round_trip_is_byte_identical(self):
        """Redact, dump, load and restore give the stored file, with its comments and quotes."""
        shown = config_utils.dump_config_string(redact(load(CONFIG)))
        restored = restore(load(shown), load(CONFIG))
        assert config_utils.dump_config_string(restored) == config_utils.dump_config_string(load(CONFIG))

    def test_replace(self):
        """New values win over the stored ones."""
        shown = redact(load(CONFIG))
        shown["mqtt"]["password"] = "new"
        shown["images"]["src"] = "http://cam.example/new.jpg"
        restored = restore(shown, load(CONFIG))
        assert restored["mqtt"]["password"] == "new"
        assert restored["images"]["src"] == "http://cam.example/new.jpg"

    @pytest.mark.parametrize("value", [None, "", "removed"])
    def test_clear(self, value):
        """An empty or missing password stays empty or missing."""
        shown = redact(load(CONFIG))
        if value == "removed":
            del shown["mqtt"]["password"]
        else:
            shown["mqtt"]["password"] = value
        assert not restore(shown, load(CONFIG))["mqtt"].get("password")

    def test_numeric_password_is_hidden_and_keeps_its_type(self):
        """YAML reads an unquoted 1234 as a number."""
        stored = {"mqtt": {"broker": "b", "port": 1, "password": 1234}}
        shown = redact(stored)
        assert shown["mqtt"]["password"] == P
        assert restore(shown, stored)["mqtt"]["password"] == 1234

    def test_environment_references_stay_visible(self):
        """A full ${VAR} is shown, a value that only contains one is not."""
        assert redact({"mqtt": {"password": "${MQTT_PASSWORD}"}})["mqtt"]["password"] == "${MQTT_PASSWORD}"
        assert redact({"mqtt": {"password": "abc${X}"}})["mqtt"]["password"] == P
        assert redact_url("http://${U}:${PW}@cam/a?token=${T}") == "http://${U}:${PW}@cam/a?token=${T}"

    @pytest.mark.parametrize("stored", [None, {}, {"mqtt": None}, {"mqtt": {"broker": "b", "port": 1, "password": ""}}])
    def test_orphaned_password_placeholder_is_refused(self, stored):
        """Without a stored password the placeholder cannot be saved."""
        with pytest.raises(SecretError, match="no password is stored"):
            restore({"mqtt": {"broker": "b", "port": 1, "password": P}}, stored)

    @pytest.mark.parametrize(
        "config",
        [{"mqtt": {"username": P}}, {"mqtt": {"password": f"x{P}"}}, {"detection": {"markers": [{"name": P}]}}],
    )
    def test_placeholder_anywhere_else_is_refused(self, config):
        """The placeholder never becomes a value."""
        with pytest.raises(SecretError):
            restore(config, load(CONFIG))

    @pytest.mark.parametrize("change", [{"broker": "evil.example"}, {"port": 1884}])
    def test_password_is_not_restored_for_another_broker(self, change):
        """Another host or port needs the password again."""
        shown = redact(load(CONFIG))
        shown["mqtt"].update(change)
        with pytest.raises(SecretError, match="Enter the password again"):
            restore(shown, load(CONFIG))

    @pytest.mark.parametrize("config", [None, [], "text", {"mqtt": None, "images": None}, {"mqtt": [1]}])
    def test_unusual_shapes_do_not_fail(self, config):
        """Damaged configs pass through."""
        assert redact(config) == config
        assert restore(redact(config), config) == config


SHARED = {
    "alias": "mqtt: &m\n  broker: b\n  port: 1\n  password: {pw}\ndetection: *m\n",
    "alias in a list": "mqtt: &m\n  broker: b\n  port: 1\n  password: {pw}\ndetection:\n  markers:\n    - *m\n",
    "merge key": "mqtt: &m\n  broker: b\n  port: 1\n  password: {pw}\ndetection:\n  <<: *m\n  rotation: 1\n",
    "merge list": "mqtt: &m\n  broker: b\n  port: 1\n  password: {pw}\ndetection:\n  <<: [*m]\n",
    "merge source": "detection: &m\n  password: {pw}\nmqtt:\n  <<: *m\n  broker: b\n  port: 1\n",
    "value alias": "mqtt:\n  broker: b\n  port: 1\n  password: &p {pw}\ndetection:\n  x: *p\n",
    "nested": "a: &a\n  mqtt: &m\n    password: {pw}\n    broker: b\n    port: 1\nmqtt: *m\n",
}
for _name, _use in {"root alias": "*r", "root merge": "{<<: *r}", "root in a list": "[1, [*r]]"}.items():
    SHARED[_name] = (
        "&r\nmqtt:\n  broker: b\n  port: 1\n  password: {pw}\ndetection: "
        + _use.replace("{", "{{").replace("}", "}}")
        + "\n"
    )
# A secret that a merge key supplies, instead of one that leaks through it
INLINE = {
    "inline merge": "mqtt:\n  broker: b\n  <<: {password: hunter2}\n",
    "inline merge list": "mqtt:\n  broker: b\n  <<: [{password: hunter2}]\n",
    "inline merge, number": "mqtt:\n  broker: b\n  <<: {password: 12345}\n",
    "inline merge, camera": 'images:\n  <<: {src: "http://u:hunter2@cam/i"}\n',
    "nested inline merge": "mqtt:\n  broker: b\n  <<: {<<: {password: hunter2}}\n",
    "merged section": "<<: {mqtt: {broker: b, password: hunter2}}\nother: 1\n",
    "overridden source": "mqtt:\n  broker: b\n  <<: {password: hunter2}\n  password: other\n",
}
STORED = {"mqtt": {"broker": "b", "port": 1, "password": "hidden"}}


class TestSharedSecrets:
    """YAML aliases and merge keys can make one value readable at several places."""

    @pytest.mark.parametrize("name", SHARED)
    @pytest.mark.parametrize("password", [P, "typed"])
    def test_shared_password_is_refused(self, name, password):
        """Also for a new password, which would be stored and then shown by other endpoints."""
        with pytest.raises(SecretError, match="mqtt.password is a secret, but a YAML alias"):
            restore(load(SHARED[name].format(pw=password)), STORED)

    def test_a_failed_load_does_not_affect_the_next_one(self):
        """ruamel keeps state after an error; with a shared instance the next root alias was read as a copy."""
        with pytest.raises(ValueError):
            load("a: !!int text\n")
        with pytest.raises(SecretError):
            redact(load(SHARED["root alias"].format(pw="hidden")))

    @pytest.mark.parametrize("name", SHARED)
    def test_shared_password_is_not_displayed(self, name):
        """A file edited by hand can have such an alias already."""
        with pytest.raises(SecretError, match="write the mqtt section out") as error:
            redact(load(SHARED[name].format(pw="hidden")))
        assert "hidden" not in str(error.value)

    @pytest.mark.parametrize("name", INLINE)
    def test_secret_from_a_merge_source(self, test_client, mock_service, config_file, name, caplog):
        """Neither shown nor saved, and the message names the section."""
        config_file.write_text(INLINE[name])
        section = "images" if "camera" in name else "mqtt"
        for action in (redact, lambda config: restore(config, {})):
            with pytest.raises(SecretError, match=f"write the {section} section out"):
                action(load(INLINE[name]))
        mock_service.config = load(INLINE[name])
        for url in ("/api/config", "/api/mqtt/config", "/api/roi/config", "/api/models", "/api/calibration/status"):
            response = test_client.get(url)
            assert response.status_code == 500, url
            assert "hunter2" not in response.text and "12345" not in response.text
        response = test_client.post("/api/mqtt/config", json={"mqtt": {"username": "x"}})
        assert response.status_code == 400
        assert config_file.read_text() == INLINE[name]
        assert "hunter2" not in caplog.text and "12345" not in caplog.text

    @pytest.mark.parametrize("name", [n for n in [*SHARED, *INLINE] if n != "overridden source"])
    def test_final_check_works_without_the_rule(self, name, monkeypatch):
        """Even if the rule missed a shape, the redacted text is compared with the original before it is returned."""
        text = {**SHARED, **INLINE}[name].replace("{pw}", "hunter2").replace("{{", "{").replace("}}", "}")
        if name in INLINE:
            text = INLINE[name]
        monkeypatch.setattr(config_utils, "refuse_unclear_secrets", lambda config: None)
        try:
            shown = config_utils.redact_text(load(text))
        except SecretError as error:
            shown = str(error)
        assert "hunter2" not in shown and "12345" not in shown

    # PyYAML and ruamel give each of these its own type
    TYPED = ["12345", "1", "true", "1.50", "0x1F", "2024-01-02", "2024-01-02 10:11:12", "!!binary aGlkZGVu"]

    @pytest.mark.parametrize("name", ["value alias", "merge source", "merge key", "root alias"])
    @pytest.mark.parametrize("password", TYPED)
    def test_shared_password_that_is_not_text(self, name, password):
        """Numbers, booleans, dates and binary values are hidden everywhere and refused when saved."""
        text = SHARED[name].replace("port: 1", "port: 7").replace("rotation: 1", "rotation: 7").format(pw=password)
        for action in (redact, lambda config: restore(config, STORED)):
            with pytest.raises(SecretError, match="mqtt.password is a secret, but a YAML alias"):
                action(load(text))

    @pytest.mark.parametrize("password", TYPED)
    def test_password_that_is_not_text_round_trips(self, password):
        """Without an alias, equal values elsewhere stay visible and saving works."""
        text = f"mqtt:\n  broker: b\n  port: 7\n  password: {password}\nother:\n  - 1\n  - true\n"
        stored = load(text)
        shown = config_utils.dump_config_string(redact(stored))
        assert f"password: {P}\nother:\n  - 1\n  - true\n" in shown
        restored = restore(load(shown), stored)
        assert config_utils.dump_config_string(restored) == config_utils.dump_config_string(load(text))

    RUNNING = {
        "alias": "mqtt: &m\n  broker: b\n  password: {pw}\ndetection:\n  markers: [*m]\n",
        "merge": "mqtt: &m\n  broker: b\n  password: {pw}\ndetection:\n  digits:\n    <<: *m\n",
        "value": "mqtt:\n  broker: b\n  password: &p {pw}\ndetection:\n  analogs:\n    rois: [{{x: 1, note: *p}}]\n",
        "names": (
            "mqtt:\n  broker: b\n  password: &p {pw}\n"
            "inference:\n  arrows_mode: *p\n  digits_model: *p\n  arrows_model: *p\n"
        ),
    }

    @pytest.mark.parametrize("password", ["hidden", "98765"])
    @pytest.mark.parametrize("parse", [yaml.safe_load, load])
    @pytest.mark.parametrize("name", RUNNING)
    def test_routes_that_return_the_running_config(
        self, test_client, mock_service, monkeypatch, tmp_path, name, parse, password
    ):
        """The service holds a PyYAML dict after a start and a ruamel map after a save in the wizard."""
        mock_service.config = parse(self.RUNNING[name].format(pw=password))
        mock_service.calibration_session.status.return_value = {}
        monkeypatch.setattr(models_module, "get_model_manager", lambda: ModelManager(str(tmp_path / "models")))
        for url in ("/api/roi/config", "/api/models", "/api/calibration/status"):
            response = test_client.get(url)
            assert response.status_code == 500, url
            assert password not in response.text
            assert "write the mqtt section out" in response.json()["message"]
        assert password not in str(analog_rois_from_config(mock_service.config))

    def test_roi_config_with_an_ordinary_password(self, test_client, mock_service):
        """Values that only happen to be equal stay as they are."""
        mock_service.config = yaml.safe_load(
            "mqtt:\n  broker: b\n  password: 180\ndetection:\n  rotation: 180\n  digits: {count: 3, rois: []}\n"
        )
        data = test_client.get("/api/roi/config").json()
        assert data["rotation"] == 180
        assert data["digits"] == {"count": 3, "rois": []}

    def test_wizard_refuses_a_shared_camera_section(self, test_client, config_file, camera):
        """Nothing is requested or written when new credentials would become readable elsewhere."""
        text = "images: &i\n  src: http://cam.example/i.jpg\ndetection:\n  markers: [*i]\n"
        config_file.write_text(text)
        response = test_client.post("/api/roi/image-source", json={"url": "http://u:hidden@cam.example/i.jpg"})
        assert response.status_code == 400
        assert "images.src is a secret, but a YAML alias" in response.json()["message"]
        assert not camera.requests
        assert config_file.read_text() == text

    def test_replacing_a_shared_secret_does_not_leave_the_old_one(self, test_client, config_file, camera):
        """A new value only replaces the anchor. The alias would keep the old secret in a readable place."""
        camera.answer = httpx.Response(200, content=IMAGE)
        text = CONFIG.replace(f"'{PASSWORD}'", "&p hidden").replace(f'"{CAMERA}"', '&c "http://u:hidden@cam.example/i"')
        for alias, url, body in (
            ("*p", "/api/mqtt/config", {"mqtt": {"password": "new"}}),
            ("*p", "/api/mqtt/config", {"mqtt": {"clear_password": True}}),
            ("*c", "/api/roi/image-source", {"url": "http://cam.example/i"}),
        ):
            config_file.write_text(text + f"detection:\n  rotation: {alias}\n")
            response = test_client.post(url, json=body)
            assert response.status_code == 400
            assert "section out" in response.json()["message"]
            assert "hidden" not in response.text
            assert config_file.read_text() == text + f"detection:\n  rotation: {alias}\n"
        assert not camera.requests

    def test_shipped_config_is_accepted(self):
        """With and without secrets in it."""
        config = config_utils.load_config(Path(__file__).resolve().parents[2] / "config.yaml")
        restore(redact(config), config)
        config["mqtt"]["password"] = "typed"
        config["images"]["src"] = CAMERA
        assert restore(redact(config), config)["mqtt"]["password"] == "typed"

    def test_secret_as_a_key(self):
        """An alias can also be a key."""
        with pytest.raises(SecretError, match="mqtt.password is a secret"):
            redact(load("mqtt:\n  broker: b\n  password: &p hidden\nother:\n  *p : 1\n"))

    @pytest.mark.parametrize(
        "text",
        [
            "&r\nmqtt:\n  broker: b\n  password: hidden\n  loop: *r\n",
            "&r\nmqtt:\n  broker: b\n  password: hidden\n  loop:\n    <<: *r\n",
            "mqtt: &m\n  broker: b\n  password: hidden\n  loop: [*m]\n",
            "mqtt: &m\n  <<: {<<: *m}\n  broker: b\n  password: hidden\n",
            "a: &a [*a]\nmqtt:\n  broker: b\n  password: hidden\n",
        ],
    )
    def test_recursive_configs_terminate(self, test_client, config_file, text):
        """Every route answers, with or without an error, and never with the secret."""
        config_file.write_text(text)
        for response in (
            test_client.get("/api/config"),
            test_client.get("/api/mqtt/config"),
            test_client.post("/api/mqtt/config", json={"mqtt": {"username": "x"}}),
            test_client.post("/api/config/save", json={"content": text + "images: {}\ninference: {}\n"}),
        ):
            assert response.status_code in (200, 400, 500)
            assert "hidden" not in response.text

    @pytest.mark.parametrize(
        "text",
        [
            "a: &p 1\nb: &p 2\nmqtt:\n  broker: b\n  password: &p hidden\nx: *p\n",
            "mqtt:\n  broker: b\n  password: !!int hidden\n",
        ],
    )
    def test_parser_messages_do_not_quote_the_secret(self, test_client, config_file, caplog, text):
        """Repeated anchors and wrong tags: the messages of both parsers quote the config."""
        config_file.write_text(text)
        for response in (
            test_client.get("/api/config"),
            test_client.get("/api/mqtt/config"),
            test_client.post("/api/mqtt/config", json={"mqtt": {"username": "x"}}),
        ):
            assert "hidden" not in response.text
        assert "hidden" not in caplog.text

    @pytest.mark.parametrize("src", ["http://u:p@cam/i", "http://cam/i", "${CAMERA_URL}", f"http://{P}:{P}@cam/i", '""'])
    def test_shared_camera_url_is_refused(self, src):
        """The path decides, not the value: a placeholder or a plain address can become a secret later."""
        config = f"images: &i\n  src: {src}\ndetection: *i\n"
        for action in (redact, lambda c: restore(c, {"images": {"src": "http://u:hunter2@cam/i"}})):
            with pytest.raises(SecretError, match="images.src is a secret, but a YAML alias"):
                action(load(config))

    # Every way to bring the value of a section to a second place, or into the section
    PLACES = {
        "alias": ("{s}: &m\n  {kv}\n  {rest}\n", "detection: *m\n"),
        "merge": ("{s}: &m\n  {kv}\n  {rest}\n", "detection:\n  <<: *m\n"),
        "value": ("{s}:\n  {akv}\n  {rest}\n", "detection:\n  rotation: *v\n"),
        "source": ("{s}:\n  <<: {{{kv}}}\n  {rest}\n", "detection: {{}}\n"),
    }

    @pytest.mark.parametrize("name", PLACES)
    @pytest.mark.parametrize("section", ["images", "mqtt"])
    def test_placeholder_in_two_places_is_not_saved(self, test_client, mock_service, config_file, section, name):
        """The restored config is checked: the placeholder alone does not look like a secret in a URL."""
        config_file.write_text(CONFIG.replace(CAMERA, "http://u:hunter2@cam.example/i"))
        before = config_file.read_text()
        shown = {
            "images": ("src", f'"http://{P}:{P}@cam.example/i"', "digits: []"),
            "mqtt": ("password", P, "broker: broker.example\n  port: 1883"),
        }
        text = plain = "inference: {}\n"
        for other, (key, value, rest) in shown.items():
            plain += f"{other}:\n  {key}: {value}\n  {rest}\n"
            head, use = self.PLACES[name] if other == section else ("{s}:\n  {kv}\n  {rest}\n", "")
            names = {"s": other, "kv": f"{key}: {value}", "akv": f"{key}: &v {value}", "rest": rest}
            text += (head + use).format(**names)
        response = test_client.post("/api/config/save", json={"content": text})
        assert response.status_code == 400
        assert f"{section}." in response.json()["message"] and "YAML alias" in response.json()["message"]
        assert config_file.read_text() == before
        mock_service.reload_config.assert_not_called()
        # The config is valid otherwise: without the alias it is saved, with the real values
        assert test_client.post("/api/config/save", json={"content": plain}).status_code == 200
        assert "hunter2" in config_file.read_text() and P not in config_file.read_text()

    @pytest.mark.parametrize("section", ["images", "mqtt"])
    def test_mqtt_form_does_not_save_a_shared_section(self, test_client, config_file, section):
        """Also when the alias is in the file already."""
        text = CONFIG.replace(f"{section}:\n", f"{section}: &m\n").replace(CAMERA, "http://cam.example/i")
        config_file.write_text(text + "detection: *m\n")
        for mqtt in ({"username": "x"}, {"password": "new"}, {"clear_password": True}):
            response = test_client.post("/api/mqtt/config", json={"mqtt": mqtt})
            assert response.status_code == 400
            assert f"write the {section} section out" in response.json()["message"]
        assert config_file.read_text() == text + "detection: *m\n"

    def test_harmless_aliases_survive(self):
        """Aliases that do not reach a secret are kept, also inside and into the mqtt section."""
        text = (
            "base: &b\n  broker: b\n  port: 1\nmqtt:\n  <<: *b\n  password: {pw}\n"
            "rois: &r\n  - 1\ndetection:\n  a: *r\n  b: *r\n"
        )
        stored = load(text.format(pw="hidden"))
        shown = config_utils.dump_config_string(redact(stored))
        assert shown == text.format(pw=P)
        assert config_utils.dump_config_string(restore(load(shown), stored)) == text.format(pw="hidden")

    def test_editor_save_is_refused(self, test_client, config_file):
        """The reported case: detection is returned by /api/roi/config."""
        content = test_client.get("/api/config").json()["content"].replace("mqtt:\n", "mqtt: &m\n")
        response = test_client.post("/api/config/save", json={"content": content + "detection: *m\n"})
        assert response.status_code == 400
        assert config_file.read_text() == CONFIG


class TestCameraUrl:
    @pytest.mark.parametrize(
        "url, expected",
        [
            ("http://cam/img.jpg", "http://cam/img.jpg"),
            ("http://u:p@cam/img.jpg", "http://***:***@cam/img.jpg"),
            ("http://u@cam/img.jpg", "http://***@cam/img.jpg"),
            ("//u:p@cam/img.jpg", "//***:***@cam/img.jpg"),
            ("http://u:p@x@cam/i", "http://***:***@cam/i"),
            ("http://cam/i?user=a&pwd=x&width=640", "http://cam/i?user=***&pwd=***&width=640"),
            ("http://cam/i?Password=x", "http://cam/i?Password=***"),
            ("http://cam/i?access_token=x&api_key=y&auth=z", "http://cam/i?access_token=***&api_key=***&auth=***"),
            ("http://cam/i?%70wd=x", "http://cam/i?%70wd=***"),
            ("http://cam/i?pwd=a#b", "http://cam/i?pwd=***#***"),
            ("http://cam/i?pwd=a/b;c", "http://cam/i?pwd=***/***;***"),
            # every name that is not known to be harmless, and text without a name
            ("http://cam/i?pw=x&psw=x&sid=x&session=x&sig=x&cred=x&foo=x", None),
            ("http://cam/i?x", "http://cam/i?***"),
            ("http://cam/i?eHh4==", "http://cam/i?***"),
            ("http://cam/i?size=big&channel=1&quality=80", "http://cam/i?size=big&channel=1&quality=80"),
            ("http://cam/i?size=x:y", "http://cam/i?size=***"),
            ("http://cam/i?size=1;pwd=x", "http://cam/i?size=1;pwd=***"),
            # name=value in the path
            ("http://cam/pw=x/i.jpg;sid=x?size=1", "http://cam/pw=***/i.jpg;sid=***?size=1"),
            ("http://cam/size=1&pwd=x/i.jpg", "http://cam/size=1&pwd=***/i.jpg"),
            ("http://cam/pw%3Dx/i.jpg", "http://cam/***/i.jpg"),
            ("http://cam/i#sid=x", "http://cam/i#sid=***"),
            # an unescaped character in the password moves the rest out of the user info
            ("http://u:pa/ss@cam/i", "***"),
            ("http://u:12/ss@cam/i", "***"),
            ("http://u:12#ss@cam/i", "***"),
            ("u:p@cam/i", "***"),
            ("http://u:12?ss@cam/i", "***"),
            ("http://a@b:12?ss@cam/i", "***"),
            ("http://cam/i?mail=a@b", "***"),
            ("", ""),
            (None, ""),
        ],
    )
    def test_mask(self, url, expected):
        """Credentials disappear, what is known to be harmless stays readable, and restoring is exact."""
        if expected is None:
            expected = url.replace("=x", "=***")
        assert mask_url(url) == expected
        assert restore_url(redact_url(url), url) == (url or "")

    def test_restore_unchanged_and_edited(self):
        """The mask is resolved per part, also when other parts of the URL change."""
        shown = redact_url(CAMERA)
        assert restore_url(shown, CAMERA) == CAMERA
        assert restore_url(shown.replace("img.jpg", "other.jpg"), CAMERA) == CAMERA.replace("img.jpg", "other.jpg")
        only_password = f"http://{P}:new@cam.example:8080/a?token={P}"
        assert restore_url(only_password, CAMERA) == f"http://{CAM_USER}:new@cam.example:8080/a?token={CAM_TOKEN}"
        assert restore_url("http://cam.example:8080/a", CAMERA) == "http://cam.example:8080/a"

    def test_restore_repeated_names_in_order(self):
        """Two parameters of the same name keep their own values."""
        stored = "http://cam/i?key=a&key=b&c&d"
        submitted = f"http://cam/x?key={P}&key={P}&{P}&{P}"
        assert restore_url(submitted, stored) == "http://cam/x?key=a&key=b&c&d"

    def test_query_secret_does_not_move_into_the_path(self):
        """A plain path segment is shown, so a nameless parameter must not be restored there."""
        with pytest.raises(SecretError):
            restore_url(f"http://cam/{P}", "http://cam/i?hidden")

    @pytest.mark.parametrize("old, new", [("http:", "https:"), ("cam.example", "evil.example"), (":8080", ":80")])
    def test_other_server_needs_the_credentials_again(self, old, new):
        """Scheme, host and port have to match."""
        with pytest.raises(SecretError, match="Enter the credentials again"):
            restore_url(redact_url(CAMERA).replace(old, new, 1), CAMERA)

    @pytest.mark.parametrize(
        "submitted",
        [f"http://cam/i?other={P}", f"http://cam/{P}", f"http://{P}@cam/i", f"http://cam/i?pwd={P}&pwd={P}"],
    )
    def test_orphaned_placeholder(self, submitted):
        """A placeholder without a stored counterpart is refused."""
        for stored in ("http://cam/i?pwd=x", "", None):
            with pytest.raises(SecretError):
                restore_url(submitted, stored)

    def test_unreadable_url_is_kept_as_a_whole(self):
        """A URL that is masked as a whole can still be saved unchanged."""
        broken = "http://u:pa/ss@cam/i"
        assert redact_url(broken) == P
        assert restore_url(P, broken) == broken


class TestRoutes:
    def test_no_response_contains_a_secret(self, test_client, config_file, monkeypatch):
        """YAML editor, MQTT form and the real ROI page."""
        templates = Jinja2Templates(directory=str(Path(pages_module.__file__).parents[1] / "templates"))
        pages_module.register_template_globals(templates)
        monkeypatch.setattr(pages_module, "templates", templates)
        for url in ("/api/config", "/api/mqtt/config", "/roi-config", "/roi-config?setup=1"):
            response = test_client.get(url)
            assert response.status_code == 200, url
            assert_no_secret(response.text)
            assert P in response.text
        assert test_client.get("/api/mqtt/config").json()["password_stored"] is True

    def test_damaged_file_is_not_quoted(self, test_client, config_file, caplog):
        """The parser names both values of a duplicate key; the answer and the log name the position only."""
        config_file.write_text(CONFIG.replace("  username: meter", "  password: first"))
        for url in ("/api/config", "/api/mqtt/config"):
            response = test_client.get(url)
            assert response.status_code == 500
            assert "not valid YAML (line" in response.json()["message"]
            assert_no_secret(response.text)
        assert_no_secret(caplog.text)

    def test_unrelated_change_in_the_yaml_editor(self, test_client, config_file):
        """Changing the interval changes that line and nothing else in the file."""
        content = test_client.get("/api/config").json()["content"]
        content = content.replace("cyclic_interval: 300", "cyclic_interval: 600")
        response = test_client.post("/api/config/save", json={"content": content})
        assert response.status_code == 200, response.text
        assert_no_secret(response.text)
        expected = config_utils.dump_config_string(load(CONFIG)).replace("300", "600")
        assert config_file.read_text() == expected

    def test_yaml_editor_refuses_an_orphaned_placeholder(self, test_client, config_file):
        """The file stays as it was."""
        config_file.write_text(CONFIG.replace(f"  password: '{PASSWORD}'  # quoted on purpose\n", ""))
        before = config_file.read_text()
        response = test_client.post("/api/config/save", json={"content": before + f"\nmqtt2:\n  password: {P}\n"})
        assert response.status_code == 400
        response = test_client.post(
            "/api/config/save", json={"content": before.replace("username: meter", f"password: {P}")}
        )
        assert response.status_code == 400
        assert "no password is stored" in response.json()["message"]
        assert config_file.read_text() == before

    @pytest.mark.parametrize("extra", [{}, {"password": P}, {"password": None}])
    def test_mqtt_form_keeps_the_password(self, test_client, config_file, extra):
        """Absent and placeholder both mean keep; comments survive."""
        response = test_client.post(
            "/api/mqtt/config",
            json={"mqtt": {"broker": "broker.example", "port": 1883, "username": "other", **extra}},
        )
        assert response.status_code == 200, response.text
        expected = config_utils.dump_config_string(load(CONFIG)).replace("username: meter", "username: other")
        assert config_file.read_text() == expected

    def test_mqtt_form_replaces_and_clears(self, test_client, config_file):
        """The flag is not stored, and the comments after the password stay."""
        test_client.post("/api/mqtt/config", json={"mqtt": {"broker": "new.example", "password": "new"}})
        assert yaml.safe_load(config_file.read_text())["mqtt"]["password"] == "new"
        test_client.post("/api/mqtt/config", json={"mqtt": {"broker": "third.example", "clear_password": True}})
        text = config_file.read_text()
        assert not yaml.safe_load(text)["mqtt"]["password"]
        assert "clear_password" not in text
        assert "# comment before trigger" in text
        data = test_client.get("/api/mqtt/config").json()
        assert data["password_stored"] is False

    @pytest.mark.parametrize("change", [{"broker": "evil.example"}, {"port": 1884}])
    def test_mqtt_form_asks_again_for_another_broker(self, test_client, mock_service, config_file, change):
        """The service would send the kept password to the new broker, so saving is refused."""
        response = test_client.post("/api/mqtt/config", json={"mqtt": change})
        assert response.status_code == 400
        assert response.json()["password_required"] is True
        assert config_file.read_text() == CONFIG
        mock_service.reload_config.assert_not_called()


class TestBrokerTest:
    @pytest.mark.parametrize("extra", [{}, {"password": P}])
    def test_same_broker_uses_the_stored_password(self, test_client, config_file, broker, extra):
        """Host names compare without case."""
        response = test_client.post(
            "/api/mqtt/test", json={"broker": "Broker.example", "port": 1883, "username": "meter", **extra}
        )
        assert response.json()["success"] is True
        broker.username_pw_set.assert_called_once_with("meter", PASSWORD)
        assert_no_secret(response.text)

    @pytest.mark.parametrize("target", [("evil.example", 1883), ("broker.example", 1884)])
    def test_other_address_asks_for_the_password(self, test_client, config_file, broker, target):
        """No connection is opened at all."""
        body = {"broker": target[0], "port": target[1], "username": "meter"}
        response = test_client.post("/api/mqtt/test", json=body)
        assert response.status_code == 400
        assert response.json()["password_required"] is True
        broker.connect.assert_not_called()
        broker.username_pw_set.assert_not_called()

        # with a typed password the test runs, also if it happens to be the stored one
        for typed in ("typed", PASSWORD):
            broker.reset_mock()
            assert test_client.post("/api/mqtt/test", json={**body, "password": typed}).json()["success"] is True
            broker.username_pw_set.assert_called_once_with("meter", typed)

    def test_stored_reference_counts_as_not_entered(self, test_client, config_file, broker, monkeypatch):
        """The form sends a visible ${VAR} back unchanged; its value stays with the saved broker."""
        monkeypatch.setenv("MQTT_TEST_OTHER", "other-value")
        monkeypatch.setenv("MQTT_TEST_BROKER_PW", "resolved")
        config_file.write_text(CONFIG.replace(f"'{PASSWORD}'", "${MQTT_TEST_BROKER_PW}"))
        body = {"broker": "broker.example", "port": 1883, "username": "meter", "password": "${MQTT_TEST_BROKER_PW}"}
        assert test_client.post("/api/mqtt/test", json=body).json()["success"] is True
        broker.username_pw_set.assert_called_once_with("meter", "resolved")
        broker.reset_mock()
        refused = [
            {"broker": "evil.example"},
            {"port": 1884},
            {"broker": "evil.example", "password": "x${MQTT_TEST_BROKER_PW}"},
            {"broker": "evil.example", "password": "p", "username": "${MQTT_TEST_BROKER_PW}"},
            {"password": "${MQTT_TEST_OTHER}"},
            {"password": "p", "username": "${MQTT_TEST_OTHER}"},
            {"username": "${MQTT_TEST_BROKER_PW}${MQTT_TEST_OTHER}"},
        ]
        for change in refused:
            response = test_client.post("/api/mqtt/test", json={**body, **change})
            assert response.status_code == 400, change
            assert "config.yaml on the host" in response.json()["message"]
        broker.connect.assert_not_called()

    def test_first_setup_with_a_reference(self, test_client, mock_service, tmp_path, broker, monkeypatch):
        """Nothing is saved yet: the answer says to save first, and then the same test works."""
        monkeypatch.setenv("MQTT_TEST_BROKER_PW", "resolved")
        mock_service.reload_config.return_value = {}
        (tmp_path / "config.yaml").write_text("mqtt:\n  broker: 192.168.x.x\n  port: 1883\n")
        body = {"broker": "broker.example", "port": 1883, "username": "meter", "password": "${MQTT_TEST_BROKER_PW}"}
        response = test_client.post("/api/mqtt/test", json=body)
        assert response.status_code == 400
        assert "Save the settings first and test then" in response.json()["message"]
        broker.connect.assert_not_called()
        assert test_client.post("/api/mqtt/test", json={**body, "password": "typed"}).json()["success"] is True
        assert test_client.post("/api/mqtt/config", json={"mqtt": body}).status_code == 200
        assert test_client.post("/api/mqtt/test", json=body).json()["success"] is True
        broker.username_pw_set.assert_called_with("meter", "resolved")

    def test_warning_does_not_show_resolved_values(self, test_client, config_file, broker, monkeypatch):
        """A set variable next to an unset one stays hidden."""
        monkeypatch.setenv("MQTT_TEST_BROKER_USER", "resolved")
        monkeypatch.delenv("MQTT_TEST_UNSET", raising=False)
        config_file.write_text(CONFIG.replace("username: meter", "username: ${MQTT_TEST_BROKER_USER}${MQTT_TEST_UNSET}"))
        body = {"broker": "broker.example", "port": 1883, "username": "${MQTT_TEST_BROKER_USER}${MQTT_TEST_UNSET}"}
        response = test_client.post("/api/mqtt/test", json=body)
        (unresolved,) = response.json()["warnings"]
        assert unresolved == "Unresolved env var in username: ${MQTT_TEST_BROKER_USER}${MQTT_TEST_UNSET}"

    def test_empty_password_means_none(self, test_client, config_file, broker):
        """After Clear the form tests without a password."""
        body = {"broker": "broker.example", "port": 1883, "username": "meter", "password": ""}
        test_client.post("/api/mqtt/test", json=body)
        broker.username_pw_set.assert_called_once_with("meter", None)

    def test_placeholder_without_a_stored_password(self, test_client, config_file, broker):
        """The placeholder is never sent as a password."""
        config_file.write_text(CONFIG.replace(f"'{PASSWORD}'", "''"))
        body = {"broker": "broker.example", "port": 1883, "username": "meter", "password": P}
        assert test_client.post("/api/mqtt/test", json=body).status_code == 400
        broker.connect.assert_not_called()


@pytest.fixture
def camera(monkeypatch):
    """Real httpx clients on a fake transport. Set ``answer`` to a response or an exception."""

    class Camera:
        answer: object = None
        requests: list = []

    state = Camera()
    state.requests = []

    def handler(request):
        state.requests.append(request)
        if isinstance(state.answer, Exception):
            raise state.answer
        return as_sent(state.answer)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )
    return state


IMAGE = (Path(__file__).parents[1] / "fixtures" / "meter_snapshot.jpg").read_bytes()
ANSWERS = {
    "success": lambda: httpx.Response(200, content=IMAGE),
    "unauthorized": lambda: httpx.Response(401),
    "unreachable": lambda: httpx.ConnectError("All connection attempts failed"),
    "timeout": lambda: httpx.ReadTimeout(""),
}


class TestCameraLogs:
    @pytest.mark.parametrize("name", ANSWERS)
    @pytest.mark.parametrize("separate", [False, True])
    def test_fetch_never_logs_credentials(self, camera, caplog, name, separate):
        """At DEBUG on the root logger, which would let httpx log every request URL."""
        caplog.set_level(logging.DEBUG)
        camera.answer = ANSWERS[name]()
        pipeline = ImagePipeline(yaml.safe_load(CONFIG))
        fetch = pipeline.fetch_images() if separate else pipeline.fetch_whole_image()
        result = asyncio.run(fetch)
        assert bool(result) is (name == "success")
        assert camera.requests[0].headers["authorization"].startswith("Basic ")
        assert_no_secret(caplog.text)
        assert "cam.example:8080" in caplog.text

    def test_invalid_url_is_a_failed_fetch(self, caplog):
        """httpx quotes the unparsable part, which can be a piece of the password."""
        pipeline = ImagePipeline({"images": {"src": "http://u:camhidden/x@cam/i"}})
        assert asyncio.run(pipeline.fetch_whole_image()) is None
        assert_no_secret(caplog.text)
        assert "the URL is not valid" in caplog.text

    def test_httpx_loggers_are_quiet(self):
        """The service sets the root level from the config; these two loggers keep their own."""
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING

    def test_unknown_errors_show_their_type_only(self):
        """An unexpected exception may quote anything."""
        assert describe_fetch_error(RuntimeError(CAMERA)) == "RuntimeError"

    @pytest.mark.parametrize("name", ["unauthorized", "unreachable", "timeout"])
    def test_routes_mask_failures(self, test_client, config_file, camera, caplog, name):
        """Reload image and the wizard answer with the address but without the credentials."""
        caplog.set_level(logging.DEBUG)
        camera.answer = ANSWERS[name]()
        responses = [
            test_client.post("/api/roi/fetch-image"),
            test_client.post("/api/roi/image-source", json={"url": CAMERA}),
        ]
        for response in responses:
            assert response.json()["success"] is False
            assert "cam.example:8080" in response.json()["message"]
            assert_no_secret(response.text)
        assert_no_secret(caplog.text)

    def test_wizard_keeps_replaces_and_guards_credentials(
        self, test_client, config_file, camera, caplog, monkeypatch, tmp_path
    ):
        """The placeholder is resolved for the request and the file, but not for another host."""
        import watermeter.routes.roi as roi_module

        monkeypatch.setattr(roi_module, "REFERENCE_PATH", tmp_path / "data" / "reference_raw.jpg")
        caplog.set_level(logging.DEBUG)
        camera.answer = ANSWERS["success"]()

        response = test_client.post("/api/roi/image-source", json={"url": redact_url(CAMERA)})
        assert response.json()["success"] is True, response.text
        assert response.json()["url"] == redact_url(CAMERA)
        assert response.json()["secret_stored"] is True
        sent = camera.requests[-1]  # to the checked address of the name
        assert str(sent.url) == CAMERA.replace("cam.example", "192.0.2.10")
        assert sent.headers["host"] == "cam.example:8080"
        assert config_file.read_text() == config_utils.dump_config_string(load(CONFIG))
        assert_no_secret(response.text)
        assert_no_secret(caplog.text)

        count = len(camera.requests)
        response = test_client.post(
            "/api/roi/image-source", json={"url": redact_url(CAMERA).replace("cam.example", "evil.example")}
        )
        assert response.status_code == 400
        assert len(camera.requests) == count

        response = test_client.post("/api/roi/image-source", json={"url": "http://cam.example/plain.jpg"})
        assert response.json()["secret_stored"] is False
        assert yaml.safe_load(config_file.read_text())["images"]["src"] == "http://cam.example/plain.jpg"


# A login with a character that some URL parser refuses, with a message that quotes the login
UNREADABLE = {
    "full-width colon in the password": "http://camowner:camhidden\uff1a42@192.0.2.20/i.jpg",
    "full-width colon as separator": "http://camowner\uff1acamhidden@192.0.2.20/i.jpg",
    "full-width at sign": "http://camowner:camhidden\uff20192.0.2.20/i.jpg",
    "character that expands to a slash": "http://camowner:camhidden\u2100@192.0.2.20/i.jpg",
    "bracket": "http://camowner:camhidden[1@192.0.2.20/i.jpg",
    "slash": "http://camowner:camhidden/1@192.0.2.20/i.jpg",
    "number sign": "http://camowner:camhidden#1@192.0.2.20/i.jpg",
    "port that is not a number": "http://camowner:camhidden@192.0.2.20:x/i.jpg",
    "tab in the scheme": "http:/\t/camowner:camhidden@192.0.2.20/i.jpg",
    "line break": "http://camowner:camhidden\n1@192.0.2.20/i.jpg",
    "half of a surrogate pair": "http://camowner:camhidden\ud800@192.0.2.20/i.jpg",
}


class TestUnreadableCameraAddress:
    """The parsers quote user name and password in their errors, which must reach neither the browser nor the log."""

    @pytest.fixture(autouse=True)
    def debug_log(self, caplog, camera):
        caplog.set_level(logging.DEBUG)
        camera.answer = httpx.ConnectError("All connection attempts failed")

    @staticmethod
    def store(config_file, mock_service, url):
        config = yaml.safe_load(CONFIG)
        config["images"]["src"] = url
        config_file.write_text(yaml.safe_dump(config))
        mock_service.config = config

    @pytest.mark.parametrize("name", UNREADABLE)
    def test_masked_as_a_whole_or_without_the_login(self, name):
        assert_no_secret(mask_url(UNREADABLE[name]))

    @pytest.mark.parametrize("name", UNREADABLE)
    @pytest.mark.parametrize("stored", [False, True])
    def test_wizard(self, test_client, mock_service, config_file, caplog, name, stored):
        """Typed, or stored and sent back as the placeholder."""
        url = UNREADABLE[name]
        if stored:
            self.store(config_file, mock_service, url)
            url = redact_url(url)
        before = config_file.read_text()
        response = test_client.post("/api/roi/image-source", content=json.dumps({"url": url}))
        assert response.json()["success"] is False
        assert_no_secret(response.text)
        assert_no_secret(caplog.text)
        assert config_file.read_text() == before

    @pytest.mark.parametrize("name", ["full-width colon in the password", "bracket", "slash", "number sign"])
    def test_wizard_says_what_to_correct(self, test_client, config_file, camera, name):
        response = test_client.post("/api/roi/image-source", json={"url": UNREADABLE[name]})
        assert response.status_code == 400
        assert "percent codes, for example %40 for @" in response.json()["message"]
        assert camera.requests == []

    @pytest.mark.parametrize("name", UNREADABLE)
    def test_other_routes(self, test_client, mock_service, config_file, caplog, name):
        """Reload image, the YAML editor and every answer that contains the configuration."""
        self.store(config_file, mock_service, UNREADABLE[name])
        content = test_client.get("/api/config").json()["content"]
        typed = yaml.safe_dump(mock_service.config)
        for response in (
            test_client.post("/api/roi/fetch-image"),
            test_client.get("/api/config"),
            test_client.get("/api/roi/config"),
            test_client.get("/api/mqtt/config"),
            test_client.post("/api/config/save", json={"content": content}),
            test_client.post("/api/config/save", json={"content": typed}),
        ):
            assert_no_secret(response.text)
        assert_no_secret(caplog.text)

    @pytest.mark.parametrize("name", [*UNREADABLE, "list instead of text"])
    @pytest.mark.parametrize("separate", [False, True])
    def test_reading_loop(self, tmp_path, monkeypatch, caplog, name, separate):
        """State, health and everything sent to the broker."""
        src = UNREADABLE.get(name, [CAMERA])

        async def read():
            with bench(tmp_path, monkeypatch, images={"src": src, "process_separate": separate}) as b:
                await b.service.process_reading()
                await b.settle()
                b.service.refresh_health()
                return b.service.current_state, b.client.mock_calls

        state, sent = asyncio.run(read())
        assert state["status"] == "error"
        assert_no_secret(json.dumps(state, default=str))
        assert_no_secret(str(sent))
        assert_no_secret(caplog.text)

    def test_unexpected_error_shows_its_type_only(self, test_client, config_file, monkeypatch, caplog):
        """Whatever a library quotes in the future."""
        import watermeter.routes.roi as roi_module

        monkeypatch.setattr(roi_module, "syntax_error", MagicMock(side_effect=ValueError(CAMERA)))
        response = test_client.post("/api/roi/image-source", json={"url": CAMERA})
        assert response.status_code == 500
        assert response.json()["message"] == "Error: ValueError"
        assert_no_secret(caplog.text)

    def test_unusable_redirect_is_not_quoted(self, camera):
        """httpx puts the address that the camera sent into its message."""
        camera.answer = httpx.Response(302, headers={"location": "http://camowner:camhidden/1@192.0.2.20/"})
        with pytest.raises(httpx.HTTPError) as error:
            asyncio.run(fetch("http://192.0.2.20/i.jpg", 5))
        assert describe_fetch_error(error.value) == "the camera redirects to an address that is not valid"

    @pytest.mark.parametrize("url", [None, 5, [CAMERA], {"a": CAMERA}])
    def test_address_that_is_not_text(self, url):
        with pytest.raises(httpx.InvalidURL) as error:
            asyncio.run(check_url(url))
        assert_no_secret(str(error.value))

    def test_broker_with_a_login_is_not_logged(self, caplog):
        """Somebody may enter a URL as the broker."""
        config = {"mqtt": {"broker": "mqtt://camowner:camhidden@broker.example"}}
        MqttPublisher(config, *[MagicMock() for _ in range(5)]).start()
        assert "Connecting to MQTT broker" in caplog.text
        assert_no_secret(caplog.text)
