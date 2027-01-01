"""Whatever single value config.yaml has, the service starts, shows Home, talks to the broker, reads and reloads (D6).

Goes through every setting of the schema. Only camera, models and broker are fake. All meter values are invented.
"""

import asyncio
import copy
import logging
import math
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import numpy as np
import paho.mqtt.client
import pytest
import yaml

import watermeter.app as app_module
from watermeter import config_check, config_utils, image_pipeline, inference, watermeter_service
from watermeter.recognition import ModelLock

ROOT = Path(__file__).resolve().parents[2]
MISSING = object()
VALUES = {
    "missing": MISSING,
    "null": None,
    "empty": "",
    "text": "x y",
    "list": [1],
    "section": {"a": 1},
    "negative": -7.5,
    "zero": 0,
    "fraction": 2.5,
    "nan": math.nan,
    "infinite": math.inf,
}
FEWER_VALUES = {  # the others change nothing, and the test runs on every push
    "boolean": ("missing", "null", "text", "list"),
    "string": ("missing", "null", "empty", "text", "list", "negative", "zero"),
}
ROI = {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2}
_, JPEG = cv2.imencode(".jpg", np.random.default_rng(1).integers(0, 255, (60, 60, 3), np.uint8))
JPEG = JPEG.tobytes()

CAUGHT = ("MQTT", "Publishing", "Error evaluating", "Inference failed", "confirmation")


def settings(schema=config_utils.CONFIG_SCHEMA, path=()):
    """Path of every setting and section and of the fields of a region, with its type."""
    for key, sub in schema.get("properties", {}).items():
        yield (*path, key), sub.get("type")
        yield from settings(sub, (*path, key))
    if schema.get("items", {}).get("type") in ("object", "array"):
        yield (*path, 0), schema["items"]["type"]
        yield from settings(schema["items"], (*path, 0))


CASES = [
    (path, name)
    for path, kind in settings()
    for name in FEWER_VALUES.get(str(kind), VALUES)
]


def with_value(config, path, value):
    config = copy.deepcopy(config)
    node = config
    for key in path[:-1]:
        node = node[key]
    if value is not MISSING:
        node[path[-1]] = value
    elif isinstance(node, list):
        node.pop(path[-1])
    else:
        node.pop(path[-1], None)
    return config


@pytest.fixture
def config(tmp_path):
    """The shipped config with everything switched on, so that every setting is used."""
    config = yaml.safe_load((ROOT / "config.yaml").read_text())
    config["images"].update(src="http://camera.example/image.jpg", timeout=30, fetch_delay=0)
    config["detection"] = {
        "rotation": 1.5,
        "fisheye_correction": 0.1,
        "digits": {"count": 3, "rois": [dict(ROI) for _ in range(3)]},
        "analogs": {"count": 4, "rois": [dict(ROI) for _ in range(4)]},
        "markers": [dict(ROI)],
    }
    config["alignment"].update(method="template", archive_raw_images=True, archive_dir=f"{tmp_path}/archive")
    config["trigger"]["mode"] = "both"
    config["mqtt"].update(broker="broker.example", username="meter", password="invented")
    config["homeassistant"]["enabled"] = True
    config["health"] = {"max_reading_age_minutes": 30, "max_consecutive_rejections": 10}
    config["inference"]["opencv_arrows"] = {"hue_ranges": [[0, 180]], "saturation_min": 0, "value_min": 0}
    config["inference"]["calibrated_arrows"] = {"calibration_file": f"{tmp_path}/cal.json", "tip_percentile": 95}
    config["inference"]["data_collection"]["enabled"] = True
    config["correction"].update(enabled=True, min_signal_agreement=1)
    config["confirmation"]["enabled"] = True
    config["low_confidence"].update(save_path=f"{tmp_path}/training", save_rate_limit=0)
    config["persistence"]["state_file"] = f"{tmp_path}/state.json"
    return config


class Models:
    """Fake recognition with the real dial detectors. Everything has a low confidence, so every check has work."""

    models_loaded = True
    lock = ModelLock()
    detector = None

    def initialize(self, config):
        for mode in ("opencv", "calibrated"):
            detector = inference._create_arrows_backend(
                {**config, "inference": {**config["inference"], "arrows_mode": mode}}
            )
            assert detector.predict_from_bytes(JPEG)
        Models.detector = detector  # every call makes a new instance

    reload_models = initialize

    def get_classifier(self, model_type):
        return self.detector

    def update_arrow_rois(self, rois, picture=None):
        pass

    def predict_from_bytes(self, model_type, image_bytes, image_id=None):
        return self.predict_detailed_from_bytes(model_type, image_bytes)[0]

    def predict_detailed_from_bytes(self, model_type, image_bytes, top_k=3, image_id=None):
        classes = ["0", "1", "2"] if model_type == "digits" else ["0.0", "1.0", "2.0"]
        return [{"class": c, "confidence": x} for c, x in zip(classes, (0.4, 0.3, 0.3))][: min(top_k, 3)]


class Problems(logging.Handler):
    """Errors that the service catches and only logs."""

    def __init__(self):
        super().__init__(logging.ERROR)
        self.texts = []

    def emit(self, record):
        self.texts.append(record.getMessage())


@pytest.fixture
def run(config, tmp_path, monkeypatch):
    """Returns a function that starts the app with a config, reads twice, reloads, and tells what failed."""
    current = {}
    monkeypatch.chdir(tmp_path)  # for relative paths
    monkeypatch.setitem(config_check.DEFAULTS, "persistence.state_file", f"{tmp_path}/default/state.json")
    monkeypatch.setitem(config_check.DEFAULTS, "low_confidence.save_path", f"{tmp_path}/default/training")
    monkeypatch.setattr(config_utils.config_store, "read_text", lambda path: "")
    monkeypatch.setattr(config_utils, "_parse", lambda *args: copy.deepcopy(current["config"]))  # YAML takes too long
    monkeypatch.setattr(watermeter_service, "get_inference_service", Models)
    monkeypatch.setattr(inference, "get_inference_service", Models)
    monkeypatch.setattr(watermeter_service, "CalibrationSession", MagicMock())
    monkeypatch.setattr(watermeter_service.WatermeterService, "_get_active_model_name", lambda self, kind: "model")
    monkeypatch.setattr(image_pipeline.ImagePipeline, "REFERENCE_PATH", tmp_path / "none.jpg")

    class Connected:
        """Accepts what paho accepts."""

        def __init__(self, **kwargs):
            self.real = REAL_CLIENT(**kwargs)

        def is_connected(self):
            return True

        def connect_async(self, host, port, keepalive):
            self.real.connect_async(host, port, keepalive)

        def subscribe(self, topic, qos=0):
            if not isinstance(topic, str) or not topic:
                raise ValueError("Invalid topic.")

        def publish(self, topic, payload=None, qos=0, retain=False):
            if not isinstance(topic, str) or not topic:
                raise ValueError("Invalid topic.")
            return SimpleNamespace(wait_for_publish=lambda timeout: None)

        def will_set(self, topic, *args, **kwargs):
            self.publish(topic)

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(paho.mqtt.client, "Client", Connected)

    async def nothing(*args):
        pass

    async def fetch(url, timeout):
        url.rsplit("/", 1)
        async with asyncio.timeout(timeout):
            return SimpleNamespace(content=JPEG)

    @asynccontextmanager
    async def session(timeout):
        yield lambda url: fetch(url, timeout)

    async def sleep(seconds):
        if not seconds < math.inf:
            raise ValueError("this would wait forever")

    monkeypatch.setattr(app_module, "_auth_startup", nothing)
    monkeypatch.setattr(image_pipeline, "asyncio", SimpleNamespace(sleep=sleep, timeout=asyncio.timeout))
    monkeypatch.setattr(image_pipeline, "session", session)
    monkeypatch.setattr(image_pipeline, "fetch", fetch)
    folder = tmp_path / "training" / "digits" / "input"
    folder.mkdir(parents=True)

    async def reading(service):
        service._rate_tracker.restore([(0.0001 * i, datetime.now() - timedelta(minutes=9 - i)) for i in range(5)])
        service.previous_value, service.last_update_time = 0.0004, datetime.now() - timedelta(minutes=5)
        await service.process_reading()
        failure = service.current_state.get("failure_stage")
        service._confirmation_manager.should_request(1.0, [], {})
        pending = service._pending_confirmation is not None
        service._cancel_confirmation_timer()
        service._pending_confirmation = None
        if service._setup_missing():
            return None  # nothing is read, and Home and Home Assistant say so
        # "timeout": without time for an answer the question ends while the training images are saved
        assert pending or failure or service.current_state["status"] in ("rejected", "waiting", "warning", "timeout")
        return f"reading: {failure} {service.current_state.get('failure_detail')}" if failure else None

    async def steps(bad):
        for picture in ("a", "b"):
            (folder / f"{picture}.jpg").write_bytes(JPEG)
        current["config"] = bad
        try:
            service = watermeter_service.WatermeterService("config.yaml")
        except Exception as e:
            return f"start: {e!r}"
        monkeypatch.setattr(app_module, "get_service", lambda: service)
        monkeypatch.setattr(service, "process_reading", nothing)
        try:
            async with app_module.lifespan(app_module.app):
                del service.process_reading
                service.mqtt_client.on_connect(service.mqtt_client, None, None, 0, None)
                await asyncio.sleep(0)
                try:
                    service.refresh_health()
                except Exception as e:
                    return f"health: {e!r}"
                service.reading_view()
                failed = await reading(service)
                service.reading_view()
                if failed:
                    return failed
                current["config"] = config
                service.reload_config(config_utils.load_runtime_config("config.yaml"))
                current["config"] = bad
                service.reload_config(config_utils.load_runtime_config("config.yaml"))
                service.reading_view()
                return await reading(service)
        except Exception as e:
            return f"running: {e!r}"

    root, results = logging.getLogger(), {}
    level, handlers = root.level, list(root.handlers)
    disabled = logging.root.manager.disable
    # Writing warnings takes a fifth of the time. Only disable() also clears what each logger remembers about it.
    logging.disable(logging.WARNING)
    with asyncio.Runner() as runner:

        def result(bad):
            current["config"] = bad
            same = repr(config_utils.load_runtime_config("config.yaml"))  # most values lead to the same default
            if same not in results:
                results[same] = start(bad)
            return results[same]

        def start(bad):
            problems = Problems()
            root.handlers[:] = [problems]
            try:
                failed = runner.run(steps(bad))
            finally:
                for handler in root.handlers:
                    handler.close()
                root.handlers[:] = handlers
                root.setLevel(level)
            caught = [t for t in problems.texts if any(word in t for word in CAUGHT)]
            return failed or (caught[0] if caught else None)

        try:
            yield result
        finally:
            logging.disable(disabled)


REAL_CLIENT = paho.mqtt.client.Client


def failures(run, config, cases):
    assert run(config) is None
    failed = {}
    for path, name in cases:
        setting = ".".join(map(str, path))
        result = run(with_value(config, path, VALUES[name]))
        if result:
            failed[f"{setting} {name}"] = result
    return [f"{case}: {result}" for case, result in failed.items()]


def test_no_single_value_stops_the_service(run, config):
    assert failures(run, config, CASES) == []


def test_no_single_value_stops_the_service_with_separate_images(run, config):
    config["images"].update(process_separate=True, digits=["digit_1", "digit_2"], arrows=["analog_1", "analog_2"])
    assert failures(run, config, [case for case in CASES if case[0][0] == "images"]) == []
