"""Every save reaches the whole running service, and restarts only what its settings changed (design D6)."""

import asyncio
import logging
from pathlib import Path
from unittest.mock import MagicMock

import paho.mqtt.client
import pytest

import watermeter.routes.models as models_module
import watermeter.watermeter_service as service_module
from watermeter import config_utils
from watermeter.model_manager import ModelManager
from watermeter.position_utils import get_position_ids
from watermeter.watermeter_service import WatermeterService

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def path(test_client, tmp_path):
    path = tmp_path / "config.yaml"
    text = (ROOT / "config.yaml").read_text().replace("192.168.x.x", "broker.example")
    path.write_text(text.replace("/data/", f"{tmp_path}/").replace("enabled: false  # Set to false", "enabled: true  #"))
    return path


@pytest.fixture
def inference(monkeypatch):
    """One inference service for reload_config and the model route."""
    inference = MagicMock()
    monkeypatch.setattr(service_module, "get_inference_service", lambda: inference)
    monkeypatch.setattr(models_module, "get_inference_service", lambda: inference)
    return inference


@pytest.fixture
def service(path, inference, monkeypatch):
    level, handlers = logging.getLogger().level, list(logging.getLogger().handlers)
    service = WatermeterService(str(path))
    monkeypatch.setattr(service, "publish_training_stats", MagicMock())
    service_module.get_service.return_value = service
    service.start_mqtt()
    paho.mqtt.client.Client.reset_mock()  # only new connections count
    yield service
    logging.getLogger().setLevel(level)
    logging.getLogger().handlers[:] = handlers


@pytest.fixture
def activate(test_client, tmp_path, monkeypatch):
    folder = tmp_path / "models" / "digits" / "m1"
    folder.mkdir(parents=True)
    (folder / "m1.xml").write_text("<xml/>")
    manager = ModelManager(str(tmp_path / "models"))
    monkeypatch.setattr(models_module, "get_model_manager", lambda: manager)
    return lambda: test_client.post("/api/models/digits/m1/activate")


def edit_by_hand(path, section, **values):
    config_utils.update_config(path, lambda config: config[section].update(values))


def parts(service):
    return {
        "service": service,
        "pipeline": service._image_pipeline,
        "plausibility": service._plausibility_checker,
        "correction": service._correction,
        "leak": service._leak_detector,
        "confirmation": service._confirmation_manager,
        "low confidence": service._low_confidence,
        "mqtt": service._mqtt,
    }


def test_region_save_reaches_every_part(test_client, service, path):
    edit_by_hand(path, "detection", digits={"count": 4, "rois": [{"x": 0, "y": 0, "width": 0.1, "height": 0.1}] * 4})
    assert test_client.post("/api/roi/rotation", json={"rotation": 7}).status_code == 200
    for name, part in parts(service).items():
        assert part.config["detection"]["rotation"] == 7, name
    assert len(get_position_ids(service._plausibility_checker.config)[0]) == 4
    assert len(get_position_ids(service._correction.config)[0]) == 4


def test_activation_reaches_every_part_and_loads_the_model_once(service, activate, inference):
    assert activate().status_code == 200
    for name, part in parts(service).items():
        assert part.config["inference"]["digits_model"].endswith("m1.xml"), name
    inference.reload_models.assert_called_once()
    assert activate().status_code == 200  # again: the files can be new
    assert inference.reload_models.call_count == 2
    paho.mqtt.client.Client.assert_not_called()


def test_model_changed_in_the_file_is_loaded(test_client, service, path, inference):
    edit_by_hand(path, "inference", digits_model="/app/models/digits/other/other.xml")
    test_client.post("/api/roi/rotation", json={"rotation": 7})
    inference.reload_models.assert_called_once_with(service.config)


def test_broker_edited_by_hand_reconnects(test_client, service, path):
    edit_by_hand(path, "mqtt", broker="other.example")
    assert test_client.post("/api/roi/rotation", json={"rotation": 7}).status_code == 200
    paho.mqtt.client.Client.assert_called_once()
    assert service._mqtt.config["mqtt"]["broker"] == "other.example"


@pytest.mark.parametrize("publishing", [True, False])
def test_region_save_restarts_nothing(test_client, service, inference, publishing):
    """The switch for publishing works until the restart and is not in the file: a save must not turn it back."""
    service.toggle_ha_publish(publishing)
    client = service.mqtt_client
    client.reset_mock()
    paho.mqtt.client.Client.reset_mock()  # the switch itself reconnects
    for request in (
        test_client.post("/api/roi/rotation", json={"rotation": 7}),
        test_client.post("/api/roi/fisheye", json={"fisheye_correction": 0.1}),
        test_client.delete("/api/roi/markers"),
        test_client.delete("/api/roi/digits"),
    ):
        assert request.status_code == 200
    assert service.mqtt_client is client
    client.disconnect.assert_not_called()
    paho.mqtt.client.Client.assert_not_called()
    inference.reload_models.assert_not_called()
    assert service.ha_publish_enabled is publishing
    assert service.current_state["ha_publish_enabled"] is publishing


def test_changed_publish_setting_replaces_the_switch(service):
    service.toggle_ha_publish(True)
    off = {**service.config, "homeassistant": {**service.config["homeassistant"], "enabled": False}}
    service.reload_config(off)
    assert service.ha_publish_enabled is False


def test_region_save_keeps_the_cyclic_wait(service, path):
    from watermeter import config_changes

    async def run():
        edit_by_hand(path, "trigger", mode="cyclic", cyclic_interval=300)
        service.reload_config(config_utils.load_runtime_config(path))
        service.start_cyclic_loop()
        waiting = service._scheduler._cyclic_task
        assert waiting is not None
        await config_changes.update_running_config(lambda config: config["detection"].update(rotation=7))
        assert service.config["detection"]["rotation"] == 7
        assert service._scheduler._cyclic_task is waiting and not waiting.cancelled()

        edit_by_hand(path, "trigger", cyclic_interval=60)
        await config_changes.update_running_config(lambda config: config["detection"].update(rotation=8))
        assert service._scheduler._cyclic_task is not waiting and service._scheduler.cyclic_interval == 60
        service.stop_cyclic_loop()

    asyncio.run(run())


def test_reload_config_is_the_only_way_in():
    package = Path(service_module.__file__).parent
    found = [f.name for f in package.rglob("*.py") if "service().config =" in f.read_text() or "service.config =" in f.read_text()]
    assert found in ([], ["watermeter_service.py"])  # there only in a comment
