"""Unusable settings: refused by the editor, replaced at the start, named without their value (configuration-storage)."""

import copy
import logging
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

import watermeter.watermeter_service as service_module
from watermeter import config_check, config_utils
from watermeter.image_pipeline import ImagePipeline
from watermeter.position_utils import get_position_ids

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = yaml.safe_load((ROOT / "config.yaml").read_text())
ROI = {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2}
SECRET = "hidden-value"


def check(config):
    before = repr(config)
    result = config_check.check(config, config_utils.CONFIG_SCHEMA)
    assert repr(config) == before
    return result


def with_settings(*settings):
    config = copy.deepcopy(SHIPPED)
    config["detection"]["digits"]["rois"] = [dict(ROI)] * 3
    config["detection"]["analogs"]["rois"] = [dict(ROI)] * 4
    for setting, value in settings:
        *parents, name = setting.split(".")
        node = config
        for parent in parents:
            node = node.setdefault(parent, {})
        node[name] = value
    return config


def used(setting, value, *others):
    """The value with which the service runs, "missing" if the default of the code applies, and the finding."""
    config, unusable = check(with_settings((setting, value), *others))
    for name in setting.split("."):
        config = config.get(name, "missing")
    return config, [entry.setting for entry in unusable]


class TestWorkingConfigs:
    @pytest.mark.parametrize("name", ["config.yaml", "tests/fixtures/oneshot_config.yaml"])
    def test_shipped_configs_stay_the_same(self, name):
        config = yaml.safe_load((ROOT / name).read_text())
        assert check(config) == (config, [])

    @pytest.mark.parametrize(
        "setting, value",
        [
            ("trigger.cyclic_interval", 5),  # below the limit of the schema
            ("inference.device", "GPU.0"),  # not a choice of the schema
            ("inference.digits_architecture", "x"),  # unknown
            ("plausibility.reanchor_after", False),
            ("plausibility.max_rate_per_hour", float("inf")),
            ("plausibility.enable_rate_limit", None),  # an empty switch is off
            ("low_confidence.warn_enabled", "yes please"),
            ("mqtt.trigger_topic", None),  # no topic
            ("mqtt.reset_topic", ""),
            ("mqtt.password", 12345),
            ("homeassistant.device.model", 7),
            ("images.timeout", None),  # no limit
            ("images.max_fetch_seconds", 0),
            ("alignment.archive_max_age_days", 2.5),
            ("security.frame_ancestors", "http://homeassistant.example:8123"),
            ("dashboard.auto_refresh_interval", "often"),
            ("logging.level", "CRITICAL"),
            ("logging.format", "without a field"),  # not used without a file
        ],
    )
    def test_value_beyond_the_schema_is_kept(self, setting, value):
        assert used(setting, value) == (value, [])

    def test_old_markers_do_no_harm_with_features(self):
        assert used("detection.markers", [{"x": 0.1}]) == ([{"x": 0.1}], [])
        template = ("alignment.method", "template")
        assert used("detection.markers", [{"x": 0.1}], template) == ("missing", ["detection.markers"])

    def test_defaults_are_the_shipped_values(self):
        for setting, value in {**config_check.DEFAULTS, **config_check.SEPARATE_IMAGES}.items():
            node = SHIPPED
            for name in setting.split("."):
                node = node[name]
            if setting not in ("images", "mqtt", "homeassistant.device.name"):
                assert node == value, setting

    def test_defaults_are_not_shared(self):
        check({})[0]["inference"]["digits_classes"].append("x")
        assert "x" not in check({})[0]["inference"]["digits_classes"]


class TestReplacing:
    @pytest.mark.parametrize(
        "setting, value, result",
        [
            ("health.max_reading_age_minutes", "30", 30),
            ("plausibility.max_rate_per_hour", " 1.5 ", 1.5),
            ("mqtt.port", "1884", 1884),
            ("mqtt.port", 1884.0, 1884),
            ("logging.level", "info", "INFO"),
            ("homeassistant.publish_topic", 5, "5"),
            ("trigger.cyclic_interval", None, "missing"),
            ("trigger.mode", "", "missing"),
            ("plausibility.max_rate_per_hour", None, 1.5),
            ("logging.level", None, "INFO"),
            ("low_confidence.save_path", "", "/training"),
        ],
    )
    def test_usable_after_conversion_or_empty(self, setting, value, result):
        assert used(setting, value) == (result, [])

    @pytest.mark.parametrize(
        "setting, value, result",
        [
            ("health.max_reading_age_minutes", "soon", "missing"),
            ("trigger.cyclic_interval", "5 min", "missing"),
            ("trigger.cyclic_interval", float("nan"), "missing"),
            ("plausibility.max_rate_per_hour", [1.5], 1.5),
            ("plausibility.rate_history_size", 2.5, "missing"),
            ("correction.top_k", 0, "missing"),
            ("mqtt.port", 70000, "missing"),
            ("inference.opencv_arrows.value_min", "dark", "missing"),
            ("logging.level", "loud", "INFO"),
            ("logging", "INFO", {"level": "INFO"}),
            ("inference.opencv_arrows", {"hue_ranges": [[0, 15, 20]]}, {}),
        ],
    )
    def test_unusable(self, setting, value, result):
        name = setting + (".hue_ranges" if setting.endswith("opencv_arrows") else "")
        assert used(setting, value) == (result, [name])

    def test_log_format_with_a_file(self):
        assert used("logging.format", "x", ("logging.file", "/data/x.log")) == ("missing", ["logging.format"])

    def test_no_message_has_a_value(self, tmp_path, caplog):
        def poison(schema):
            return {
                key: poison(part) if part.get("type") == "object" else SECRET
                for key, part in schema["properties"].items()
            }

        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(poison(config_utils.CONFIG_SCHEMA)))
        config_utils.load_runtime_config(path)
        assert len(caplog.records) > 40 and "mqtt.port" in caplog.text
        assert SECRET not in caplog.text


class TestWhereTheDigitsAre:
    """No default can tell where the digits are, so an unusable region must not lead to a reading."""

    @pytest.mark.parametrize(
        "setting, value",
        [
            ("detection", "x"),
            ("detection.rotation", "left"),
            ("detection.digits.count", "three"),
            ("detection.analogs", "none"),
            ("detection.analogs.rois", [{**ROI, "width": 0}]),
            ("detection.analogs.rois", [{"x": 0.1}]),
            ("alignment", "features"),
        ],
    )
    def test_nothing_is_read(self, setting, value):
        config, unusable = check(with_settings((setting, value)))
        assert unusable[0].stops_readings and "No reading starts" in unusable[0].message
        assert "rois" not in config["detection"]["digits"] and "rois" not in config["detection"]["analogs"]

    def test_image_names(self):
        assert used("images.arrows", "main_ana1")[1] == ["images.arrows"]
        assert check(with_settings(("images.arrows", "x")))[0]["detection"]["digits"]["rois"]  # not used
        config, _ = check(with_settings(("images.arrows", "x"), ("images.process_separate", True)))
        assert "rois" not in config["detection"]["digits"]

    def test_empty_count_means_all_regions(self):
        config, unusable = check(with_settings(("detection.analogs.count", None)))
        assert not unusable and len(get_position_ids(config)[1]) == 4


@pytest.mark.parametrize("setting", ["detection.tilt_x", "detection.tilt_y"])
@pytest.mark.parametrize(
    ("value", "usable"), [(0, 0), (-30, -30), ("2.5", 2.5), (80, None), ("no", None), (float("inf"), None)]
)
def test_tilt(setting, value, usable):
    found, named = used(setting, value)
    assert (found, named) == ((usable, []) if usable is not None else ("missing", [setting]))


@pytest.mark.parametrize("value", [["digits"], ["houses"], "digits", 7, None])
def test_regions_to_check_never_stop_the_readings(value):
    assert check({"detection": {"regions_to_check": value}})[1] == []


@pytest.fixture
def path(test_client, tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text((ROOT / "config.yaml").read_text().replace("/data/", f"{tmp_path}/"))
    return path


@pytest.fixture
def service(path, monkeypatch):
    level, handlers = logging.getLogger().level, list(logging.getLogger().handlers)
    monkeypatch.setattr(service_module, "get_inference_service", MagicMock())
    service = service_module.WatermeterService(str(path))
    service_module.get_service.return_value = service
    yield service
    logging.getLogger().setLevel(level)
    logging.getLogger().handlers[:] = handlers


def change(path, **sections):
    """Text of the file with changed settings. None removes a section."""
    config = yaml.safe_load(path.read_text())
    for name, values in sections.items():
        if values is None:
            del config[name]
        else:
            config[name] = {**config.get(name, {}), **values} if isinstance(values, dict) else values
    return yaml.safe_dump(config)


class TestEditor:
    @pytest.fixture
    def save(self, test_client, service, path):
        return lambda **sections: test_client.post(
            "/api/config/save", json={"content": change(path, **sections), "save_option": "saveonly"}
        )

    @pytest.mark.parametrize(
        "sections, name, expected",
        [
            ({"trigger": {"cyclic_interval": f"5 {SECRET}"}}, "trigger.cyclic_interval", "a number"),
            ({"health": {"max_reading_age_minutes": SECRET}}, "health.max_reading_age_minutes", "a number"),
            ({"logging": SECRET}, "logging", "a section"),
            ({"logging": {"level": SECRET}}, "logging.level", "one of DEBUG, INFO"),
        ],
    )
    def test_unusable_setting_is_refused(self, save, path, sections, name, expected):
        before = path.read_bytes()
        answer = save(**sections)
        assert answer.status_code == 400 and answer.json()["unusable"] is True
        assert f"{name} (expected: {expected}" in answer.json()["message"] and SECRET not in answer.text
        assert path.read_bytes() == before

    @pytest.mark.parametrize(
        "sections",
        [
            {"logging": {"level": "info"}},
            {"logging": None},
            {"trigger": {"cyclic_interval": "300"}},
            {"trigger": {"cyclic_interval": 5}},
            {"health": {"max_reading_age_minutes": "30"}},
            {"plausibility": {"max_rate_per_hour": None}},
            {"detection": None},
        ],
    )
    def test_saved_config_works_after_a_restart(self, save, service, path, sections):
        assert save(**sections).status_code == 200
        for running in (service, service_module.WatermeterService(str(path))):
            running.refresh_health()
            running.reading_view()
        assert service.config == running.config

    def test_page_names_what_is_in_the_file(self, test_client, service, path):
        assert test_client.get("/api/config").json()["unusable"] == []
        path.write_text(change(path, trigger={"cyclic_interval": SECRET}, detection={"rotation": SECRET}))
        first, second = test_client.get("/api/config").json()["unusable"]
        assert first == "detection.rotation (expected: a number) cannot be used. No reading starts until it is corrected."
        assert second == "trigger.cyclic_interval (expected: a number) cannot be used. The default applies."


class TestOtherPages:
    @pytest.mark.parametrize("detection", ["", None])
    def test_region_is_saved_with_an_old_unusable_value(self, test_client, service, path, detection):
        content = change(path, health={"max_reading_age_minutes": "soon"})
        if detection is None:  # and an empty section to write to
            content = yaml.safe_dump({**yaml.safe_load(content), "detection": None, "inference": None})
        path.write_text(content)
        assert test_client.post("/api/roi/rotation", json={"rotation": 7}).status_code == 200
        assert test_client.delete("/api/roi/markers").status_code == 200
        assert test_client.delete("/api/roi/digits").status_code == 200
        assert test_client.post("/api/config/arrows-mode", json={"mode": "opencv"}).status_code == 200
        stored = yaml.safe_load(path.read_text())
        assert stored["detection"]["rotation"] == 7 and stored["health"]["max_reading_age_minutes"] == "soon"
        assert service.config["detection"]["rotation"] == 7 and service.config["health"] == {}

    def test_mqtt_is_saved_into_empty_sections(self, test_client, service, path):
        config = {**yaml.safe_load(path.read_text()), "mqtt": None, "trigger": None, "homeassistant": None}
        path.write_text(yaml.safe_dump(config))
        assert test_client.get("/api/mqtt/config").status_code == 200
        answer = test_client.post(
            "/api/mqtt/config",
            json={"mqtt": {"broker": "broker.example", "port": 1883}, "trigger": {"mode": "cyclic"}},
        )
        assert answer.status_code == 200, answer.text
        assert yaml.safe_load(path.read_text())["mqtt"]["broker"] == "broker.example"


def test_each_load_names_a_setting_once(service, path, caplog):
    path.write_text(change(path, trigger={"cyclic_interval": SECRET}))
    caplog.clear()
    service.reload_config(config_utils.load_runtime_config(path))
    for _ in range(3):
        service.refresh_health()
        ImagePipeline(service.config)
    assert caplog.text.count("cyclic_interval") == 1 and SECRET not in caplog.text


class TestUnreadableFile:
    CONTENT = {
        "syntax": (f"mqtt:\n  password: '{SECRET}\n".encode(), "line 3, column 1"),
        "encoding": (b"mqtt: \xff\xfe", "UTF-8"),
        "empty": (b"", "empty"),
        "no sections": (SECRET.encode(), "no sections"),
        "missing": (None, "cannot be read: No such file"),
    }

    @pytest.mark.parametrize("name", CONTENT)
    def test_message(self, tmp_path, name):
        content, expected = self.CONTENT[name]
        if content is not None:
            (tmp_path / "config.yaml").write_bytes(content)
        with pytest.raises(config_utils.ConfigUnreadable) as error:
            config_utils.load_runtime_config(tmp_path / "config.yaml")
        assert str(error.value).startswith("config.yaml ") and expected in str(error.value)
        assert SECRET not in str(error.value)

    def test_start_ends_with_the_message(self, tmp_path):
        content, expected = self.CONTENT["syntax"]
        (tmp_path / "config.yaml").write_bytes(content)
        code = (
            "import asyncio, watermeter.app as app\n"
            "async def start():\n"
            "    async with app.lifespan(app.app): pass\n"
            "asyncio.run(start())\n"
        )
        env = {"PYTHONPATH": f"{ROOT}:{':'.join(sys.path)}", "WATERMETER_AUTH_FILE": f"{tmp_path}/auth.json"}
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60
        )
        assert result.returncode == 1
        last = result.stderr.strip().splitlines()[-1]
        assert last.startswith("ERROR: config.yaml ") and expected in last and "on the host" in last
        assert "Traceback" not in result.stderr and SECRET not in result.stderr + result.stdout
