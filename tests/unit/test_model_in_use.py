"""What reads the digits and the dials is told by what is loaded, not by the config. Small real models."""

import asyncio
import copy
import json
import logging
from pathlib import Path

import openvino
import pytest
import yaml

from tests.unit.test_arrow_bin_width import C10, C100
from tests.unit.test_model_outputs import DIGITS, REGRESSOR, RealCore, config, position, reads, save_model
from watermeter import inference, recognition, watermeter_service
from watermeter.inference import NEEDLE_METHODS, InferenceService, Reader
from watermeter.model_manager import ModelManager

NEEDLES = {"opencv": "needle colour", "calibrated": "calibrated needle"}
PACKAGE = Path(inference.__file__).parent


@pytest.fixture(autouse=True)
def real_models(monkeypatch):
    monkeypatch.setattr(openvino, "Core", RealCore)


# ----- The inference service -----


@pytest.mark.parametrize("method", ["initialize", "reload_models"])
@pytest.mark.parametrize("mode, dials", [("model", "own_dials"), ("unknown", "own_dials"), *NEEDLES.items()])
def test_reader_and_log_in_every_mode(tmp_path, caplog, method, mode, dials):
    caplog.set_level(logging.INFO)
    service = InferenceService()
    assert service.reader("digits") is service.reader("arrows") is None  # before the start
    getattr(service, method)(config(tmp_path, arrows_mode=mode))
    assert service.reader("digits") == Reader("model", "own_digits")
    assert service.reader("arrows") == (Reader(mode) if mode in NEEDLES else Reader("model", "own_dials"))
    assert service.reader("arrows").name.lower() == dials
    assert f"digits: own_digits, dials: {service.reader('arrows').name}" in caplog.text


def test_refused_and_missing_models_read_nothing(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    service = InferenceService()
    refused = save_model(tmp_path, reads(C100, "1.0"))
    service.initialize(config(tmp_path, digits=tmp_path / "none.xml", arrows=refused))
    assert service.reader("digits") is service.reader("arrows") is None
    assert "digits: nothing, dials: nothing" in caplog.text


def test_change_that_waits_for_a_restart(tmp_path, monkeypatch):
    """The old models go on reading, and asking what reads does not wait for the recognition that hangs."""
    service = InferenceService()
    before = config(tmp_path)
    service.initialize(before)
    changed = copy.deepcopy(before)
    changed["inference"]["arrows_mode"] = "calibrated"

    def hangs(*args):
        raise recognition.RecognitionHangs(7)

    monkeypatch.setattr(service.lock, "models", hangs)
    monkeypatch.setattr(service.lock, "position", hangs)
    with pytest.raises(recognition.RecognitionHangs):
        service.reload_models(changed)
    assert service.reader("arrows") == Reader("model", "own_dials")


# ----- API -----


@pytest.fixture
def app(test_client, mock_service, tmp_path, monkeypatch):
    """The routes with real models, a real config file and a real inference service."""
    from watermeter.routes import models as routes

    folder = tmp_path / "models"
    save_model(folder / "digits", reads(DIGITS, "1"), {"classes": DIGITS, "resolution": 16}, "good")
    save_model(folder / "digits", reads(DIGITS[:4], "1"), {"resolution": 16}, "unfit")
    save_model(folder / "arrows", position(3.0), REGRESSOR, "dials")
    save_model(folder / "arrows", position(4.0), REGRESSOR, "other")
    service = InferenceService()
    manager = ModelManager(str(folder))
    monkeypatch.setattr(routes, "get_inference_service", lambda: service)
    monkeypatch.setattr(routes, "get_model_manager", lambda: manager)

    class App:
        inference = service
        path = tmp_path / "config.yaml"

        def start(self, digits="good", arrows="dials", **settings):
            paths = {t: folder / t / m / f"{m}.xml" for t, m in (("digits", digits), ("arrows", arrows))}
            values = config(tmp_path, **paths, **settings)
            self.path.write_text(yaml.safe_dump(values))
            apply(values)

        def saved(self):
            return yaml.safe_load(self.path.read_text())["inference"]

        def models(self):
            return self.checked(test_client.get("/api/models"))

        def activate(self, kind, name):
            return self.checked(test_client.post(f"/api/models/{kind}/{name}/activate"))

        @staticmethod
        def checked(answer):
            assert answer.status_code == 200, answer.text
            assert str(tmp_path) not in answer.text and "/app/" not in answer.text
            return answer.json()

    def apply(values):
        mock_service.config = values
        service.reload_models(values)
        return {"models_reloaded": True}

    async def change(update, apply_config):
        update(App.path)
        apply_config(yaml.safe_load(App.path.read_text()))

    mock_service.reload_config.side_effect = apply
    monkeypatch.setattr(routes, "change_config", change)
    return App()


READS = {"method": "model", "problem": None}


def test_healthy_models_are_listed_and_activated_as_before(app):
    app.start()
    listed = app.models()
    assert listed["active_models"] == listed["configured_models"] == {"digits": "good", "arrows": "dials"}
    assert listed["readers"] == {"digits": READS, "arrows": READS}
    answer = app.activate("arrows", "other")
    assert answer == {"success": True, "message": "Model other activated successfully", "in_use": True}
    assert app.models()["active_models"]["arrows"] == "other"


@pytest.mark.parametrize("mode", NEEDLES)
def test_dial_model_beside_the_needles(app, mode):
    app.start(arrows_mode=mode)
    listed = app.models()
    assert listed["active_models"] == {"digits": "good", "arrows": None}
    assert listed["configured_models"] == {"digits": "good", "arrows": "dials"}
    assert listed["readers"]["arrows"] == {"method": mode, "problem": None}

    answer = app.activate("arrows", "other")
    assert answer["success"] is True and answer["in_use"] is False
    assert answer["message"].startswith(f"other is selected. The dials are still read by the {NEEDLES[mode]}. ")
    assert app.saved()["arrows_mode"] == mode and app.saved()["arrows_model"].endswith("other.xml")
    assert app.inference.reader("arrows") == Reader(mode)
    assert app.models()["configured_models"]["arrows"] == "other"
    assert app.activate("digits", "good")["in_use"] is True  # the digits are not concerned


def test_refused_model_is_saved_but_not_active_and_can_be_repaired(app, tmp_path):
    app.start()
    answer = app.activate("digits", "unfit")
    assert answer["success"] is True and answer["in_use"] is False
    assert answer["message"].startswith(
        "unfit was saved, but it cannot be used. The digit model unfit: it has 4 outputs"
    )
    assert app.saved()["digits_model"].endswith("unfit.xml")
    listed = app.models()
    assert listed["active_models"]["digits"] is None and listed["configured_models"]["digits"] == "unfit"
    assert listed["readers"]["digits"]["method"] is None and "4 outputs" in listed["readers"]["digits"]["problem"]

    metadata = {"classes": DIGITS[:4], "resolution": 16}
    (tmp_path / "models/digits/unfit/metadata.json").write_text(json.dumps(metadata))
    assert app.activate("digits", "unfit")["in_use"] is True


def test_missing_file(app):
    app.start(digits="gone")
    listed = app.models()
    assert listed["active_models"]["digits"] is None and listed["configured_models"]["digits"] == "gone"
    assert listed["readers"]["digits"] == {"method": None, "problem": None}


def test_unknown_mode_is_read_and_shown_as_a_model(app):
    app.start(arrows_mode="unknown", arrows_classes=C10)
    assert app.models()["active_models"]["arrows"] == "dials"


# ----- Names in the pages -----


def test_methods_have_the_same_names_everywhere():
    roi, training = (PACKAGE / "templates/roi_config.html").read_text(), (PACKAGE / "static/training.js").read_text()
    for method, name in NEEDLE_METHODS.items():
        assert f">{name}" in roi.split(f'<option value="{method}"')[1].splitlines()[0]
        assert f"{method}: '{name.lower()}'" in training


def test_search_for_wrong_labels_names_no_model():
    script = (PACKAGE / "static/explore.js").read_text()
    search = script.split("function findMislabels()")[1].split("\n}\n")[0]
    result = (PACKAGE / "templates/explore.html").read_text().split('id="mislabel-results"')[1].split("</p>")[0]
    assert "Read ' + s.predicted_label" in search
    assert "model" not in (search + result).lower()


# ----- Home Assistant -----


@pytest.mark.parametrize("mode, dials", [("model", "own_dials"), *NEEDLE_METHODS.items()])
def test_sensors_name_what_read_the_value(tmp_path, monkeypatch, mode, dials):
    service = InferenceService()
    values = config(tmp_path, arrows_mode=mode)
    service.initialize(values)
    monkeypatch.setattr(watermeter_service, "get_inference_service", lambda: service)
    shipped = yaml.safe_load((PACKAGE.parent / "config.yaml").read_text().replace("/data/", f"{tmp_path}/"))
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({**shipped, "inference": {**shipped["inference"], **values["inference"]}}))
    level, handlers = logging.getLogger().level, list(logging.getLogger().handlers)
    try:
        app = watermeter_service.WatermeterService(str(path))
        assert app.config["inference"]["arrows_model"].endswith("own_dials.xml")
        asyncio.run(app.publish_to_mqtt(12.3, [], {}))
    finally:
        logging.getLogger().setLevel(level)
        logging.getLogger().handlers[:] = handlers
    state = json.loads(json.dumps(app._mqtt._last_state))
    assert (state["active_digits_model"], state["active_arrows_model"]) == ("own_digits", dials)
