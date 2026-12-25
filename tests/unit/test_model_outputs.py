"""The outputs of a model decide what it is, whatever its metadata.json says. Small real models, invented values."""

import json
import math
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import openvino
import pytest
from openvino import opset13 as ops

from tests.unit.reading_scenarios import Clock
from tests.unit.test_arrow_bin_width import C10, C100, _jpeg_bytes
from tests.unit.test_published_value import run, usage
from watermeter import inference, watermeter_service
from watermeter.image_pipeline import AlignmentResult
from watermeter.model_manager import ModelManager
from watermeter.training_manager import TrainingJob, TrainingManager

RealCore = openvino.Core  # conftest.py replaces it in each test
SHIPPED = {t: next((Path(__file__).parents[2] / "pretrained" / t).glob("*.xml")) for t in ("digits", "arrows")}
DIGITS = [str(i) for i in range(10)] + ["NAN"]


@pytest.fixture(autouse=True)
def real_models(monkeypatch):
    monkeypatch.setattr(openvino, "Core", RealCore)


def save_model(folder, scores, metadata=None, name="my_model"):
    """A model that gives these raw outputs for every image, as an export has them: any batch and image size."""
    path = folder / name / f"{name}.xml"
    path.parent.mkdir(parents=True)
    image = ops.parameter([-1, 3, -1, -1], np.float32)
    mean = ops.reduce_mean(image, [2, 3], keep_dims=False)
    flat = ops.matmul(mean, np.zeros((3, len(scores)), np.float32), False, False)
    openvino.save_model(openvino.Model([ops.add(flat, np.array([scores], np.float32))], [image]), path)
    if metadata is not None:
        text = metadata if isinstance(metadata, str) else json.dumps(metadata)
        (path.parent / "metadata.json").write_text(text)
    return path


def reads(classes, cls):
    return [9.0 if c == cls else 0.0 for c in classes]


def position(value):
    """The single output of a regressor for this dial position."""
    return [math.log(value / (10 - value))]


def config(folder, digits=None, arrows=None, **settings):
    digits = digits or save_model(folder, reads(DIGITS, "1"), name="own_digits")
    arrows = arrows or save_model(folder, position(3.35), name="own_dials")
    values = {"digits_classes": DIGITS, "digits_resolution": 16, "arrows_classes": C10, "arrows_resolution": 16}
    values |= {"digits_model": str(digits), "arrows_model": str(arrows), "arrows_mode": "model", "device": "CPU"}
    return {"inference": {**values, **settings}}


def loaded(folder, method="initialize", **kwargs):
    service = inference.InferenceService()
    getattr(service, method)(config(folder, **kwargs))
    return service


DAMAGED = {
    "cut off": '{"training_mode": "conti',
    "empty": "",
    "no object": "[1]",
    "binary": "\x00\x01",
    "missing": None,
}
REGRESSOR = {"training_mode": "continuous", "classes": None, "num_classes": 1, "resolution": 16}


# ----- Kind and classes -----


@pytest.mark.parametrize("method", ["initialize", "reload_models"])
@pytest.mark.parametrize("name", ["my_model", "model_arrows_x_continuous_r16_s1", "model_arrows_x_c10_r16_s1"])
@pytest.mark.parametrize("metadata", [*DAMAGED.values(), REGRESSOR, {"training_mode": "discrete", "classes": C10}, {}])
def test_model_with_one_output_is_a_regressor(tmp_path, method, name, metadata):
    service = loaded(tmp_path, method, arrows=save_model(tmp_path, position(7.3), metadata, name))
    assert service.predict_from_bytes("arrows", _jpeg_bytes())["class"] == "7.3" and not service.refusals


@pytest.mark.parametrize("method", ["initialize", "reload_models"])
@pytest.mark.parametrize("classes, width", [(C10, 1.0), (C100, 0.1)])
@pytest.mark.parametrize("name", ["my_model", "model_arrows_x_continuous_r16"])
@pytest.mark.parametrize("metadata", [*DAMAGED.values(), {"training_mode": "continuous", "classes": None}, {}])
def test_dial_model_with_several_outputs_is_a_classifier(tmp_path, method, classes, width, name, metadata):
    path = save_model(tmp_path, reads(classes, "7.0"), metadata, name)
    service = loaded(tmp_path, method, arrows=path, arrows_classes=classes)
    result = service.predict_from_bytes("arrows", _jpeg_bytes())
    assert result["class"] == "7.0" and result["bin_width"] == pytest.approx(width)


@pytest.mark.parametrize("metadata", [*DAMAGED.values(), {"classes": DIGITS}, {"classes": "x"}, {}])
def test_digit_model(tmp_path, metadata):
    service = loaded(tmp_path, digits=save_model(tmp_path, reads(DIGITS, "4"), metadata))
    assert service.predict_from_bytes("digits", _jpeg_bytes())["digit"] == "4"


WITHOUT_7 = [d for d in DIGITS if d != "7"]  # nobody labelled a 7
SHUFFLED = ["NAN", *DIGITS[:10]]


@pytest.mark.parametrize(
    "kind, trained, metadata, configured, text",
    [
        ("digits", WITHOUT_7, {"classes": WITHOUT_7}, DIGITS, "lists other classes"),
        ("digits", WITHOUT_7, "", DIGITS, "metadata.json is damaged"),
        ("digits", DIGITS, {"classes": DIGITS}, WITHOUT_7, "11 outputs, but inference.digits_classes lists 10"),
        ("digits", SHUFFLED, {"classes": SHUFFLED}, DIGITS, "or another order"),
        ("digits", ["1"], None, DIGITS, "1 outputs"),
        ("arrows", C100, "", C10, "100 outputs, but inference.arrows_classes lists 10"),
        ("arrows", C10, None, C100, "10 outputs"),
        ("arrows", C10[::-1], {"classes": C10[::-1]}, C10, "or another order"),
        ("arrows", C10, None, [], "lists 0 classes"),
        ("arrows", C10, None, None, "lists 0 classes"),
    ],
)
def test_model_without_a_fitting_list_is_refused(tmp_path, kind, trained, metadata, configured, text):
    path = save_model(tmp_path, reads(trained, trained[0]), metadata)
    service = loaded(tmp_path, **{kind: path, f"{kind}_classes": configured})
    assert service.get_classifier(kind) is None and not service.models_loaded
    assert list(service.refusals) == [kind] and text in service.refusals[kind] and "my_model" in service.refusals[kind]
    assert str(tmp_path) not in service.refusals[kind]


def test_model_without_a_class_that_was_activated_works(tmp_path):
    path = save_model(tmp_path, reads(WITHOUT_7, "8"), {"classes": WITHOUT_7})
    service = loaded(tmp_path, digits=path, digits_classes=WITHOUT_7)
    assert service.predict_from_bytes("digits", _jpeg_bytes())["class"] == "8"


def test_dial_classes_can_be_written_differently(tmp_path):
    path = save_model(tmp_path, reads(C10, "3.0"), {"classes": DIGITS[:10]})
    assert loaded(tmp_path, arrows=path).models_loaded


@pytest.mark.parametrize("with_metadata", [True, False])
def test_shipped_models_work_with_the_shipped_classes(tmp_path, with_metadata):
    paths = {}
    for kind, source in SHIPPED.items():
        (tmp_path / kind).mkdir()
        for file in source.parent.iterdir():
            if with_metadata or file.name != "metadata.json":
                (tmp_path / kind / file.name).write_bytes(file.read_bytes())
        paths[kind] = tmp_path / kind / source.name
    service = loaded(tmp_path, **paths)
    assert service.models_loaded and not service.refusals
    assert service.digits_classifier.classes == DIGITS[:10] and service.arrows_classifier.bin_width == 1.0


def test_missing_and_broken_model_files(tmp_path):
    assert loaded(tmp_path, arrows=tmp_path / "none.xml").refusals == {}  # as in a new install
    broken = tmp_path / "broken.xml"
    broken.write_text("<net")
    refusals = loaded(tmp_path / "second", arrows=broken).refusals
    assert "broken could not be loaded, see the container log" in refusals["arrows"]


def test_refusal_ends_with_a_model_that_works(tmp_path):
    service = loaded(tmp_path, arrows=save_model(tmp_path, reads(C100, "1.0")))
    assert service.refusals
    service.reload_models(config(tmp_path / "second"))
    assert service.models_loaded and service.refusals == {}


# ----- Whole readings on the real service -----


def follow(tmp_path, monkeypatch, start, digits, arrows, readings=30, **classes):
    """Read with these models and return (published value, health) at the end."""
    models = config(tmp_path, digits, arrows, **classes)["inference"]
    seen = []

    async def scenario(b):
        real = inference.InferenceService()
        real.initialize(b.service.config)
        monkeypatch.setattr(watermeter_service, "get_inference_service", lambda: real)
        await b.start(start)
        images = {f"digit_{i}": (_jpeg_bytes(), "digits") for i in (1, 2, 3)}
        images |= {f"analog_{i}": (_jpeg_bytes(), "arrows") for i in (1, 2, 3, 4)}
        aligned = AlignmentResult(success=True, image=MagicMock(), marker_confidences=[0.9, 0.9])
        for _ in range(readings):
            Clock.advance(300)
            b.camera_works()
            b.service.process_whole_image = MagicMock(return_value=(images, aligned))
            await b.service.process_reading()
            await b.settle()
        seen.append((usage(b), b.service.refresh_health()))

    run(tmp_path, monkeypatch, scenario, inference=models)
    return seen[0]


@pytest.mark.parametrize("damage", DAMAGED)
@pytest.mark.parametrize("scores, kind", [(position(3.35), "regressor"), (reads(C10, "3.0"), "classifier")])
def test_damaged_metadata_of_a_dial_model_does_not_move_the_value(tmp_path, monkeypatch, damage, scores, kind):
    """Before, a regressor read 0.0 on all dials with a confidence of 100 %."""
    path = save_model(tmp_path, scores, DAMAGED[damage])
    value, health = follow(tmp_path, monkeypatch, 111.3333, None, path)
    assert value == 111.3333 and not health.problem


@pytest.mark.parametrize("damage", DAMAGED)
def test_damaged_metadata_of_a_digit_model_does_not_move_the_value(tmp_path, monkeypatch, damage):
    path = save_model(tmp_path, reads(DIGITS, "1"), DAMAGED[damage])
    value, health = follow(tmp_path, monkeypatch, 111.3333, path, None)
    assert value == 111.3333 and not health.problem


def test_refused_model_is_a_problem_at_once_and_is_named(tmp_path, monkeypatch):
    path = save_model(tmp_path, reads(WITHOUT_7, "8"), "", name="mine")
    value, health = follow(tmp_path, monkeypatch, 888.3333, path, None, readings=1)
    assert value == 888.3333 and health.problem and health.reason == "model_refused"
    assert "the digit model mine" in health.message and "metadata.json is damaged" in health.message
    assert "Training page" in health.hint


# ----- Saving, listing, activating -----


def test_damaged_model_stays_in_the_list(tmp_path):
    manager = ModelManager(str(tmp_path))
    save_model(tmp_path / "arrows", position(3.0), "", "mine")
    save_model(tmp_path / "arrows", position(3.0), REGRESSOR, "good")
    save_model(tmp_path / "arrows", position(3.0), None, "no_metadata")
    listed = {m["id"]: m for m in manager.list_models("arrows")}
    assert set(listed) == {"mine", "good"}
    assert listed["mine"] == {"id": "mine", "model_type": "arrows", "status": "damaged"}
    assert not manager.archive_model("arrows", "mine")  # would replace the file by an almost empty one
    assert (tmp_path / "arrows/mine/metadata.json").read_text() == ""


@pytest.mark.parametrize("damage", ["cut off", "empty", "no object"])
def test_damaged_model_is_not_activated(tmp_path, damage):
    """The classes of the model before would stay in the config."""
    manager = ModelManager(str(tmp_path))
    save_model(tmp_path / "digits", reads(DIGITS, "1"), DAMAGED[damage], "mine")
    file = tmp_path / "config.yaml"
    file.write_text("inference:\n  digits_model: before.xml\n")
    with pytest.raises(ValueError, match="metadata.json is damaged"):
        manager.activate_model("digits", "mine", file)
    assert "before.xml" in file.read_text()


def test_interrupted_save_keeps_the_metadata_of_a_model(tmp_path, monkeypatch):
    manager = ModelManager(str(tmp_path))
    before = {"training_mode": "continuous"}
    assert manager.save_metadata("arrows", "dials_1", before)
    file = tmp_path / "arrows" / "dials_1" / "metadata.json"
    assert file.stat().st_mode & 0o777 == 0o644  # as before: other users of the host can read it

    def killed(_data, file, **_kwargs):
        file.write('{"training_mode": "conti')
        raise OSError("interrupted")

    monkeypatch.setattr(json, "dump", killed)
    assert not manager.save_metadata("arrows", "dials_1", {**before, "accuracy": 0.99})
    assert json.loads(file.read_text()) == before and list(file.parent.iterdir()) == [file]


def test_interrupted_record_of_a_failed_training_leaves_no_half_file(tmp_path, monkeypatch):
    training = TrainingManager.__new__(TrainingManager)
    training.model_manager = MagicMock()
    monkeypatch.setattr(training, "_get_failure_dir", lambda _job: tmp_path / "failed")
    job = TrainingJob("job", {"model_type": "arrows"})
    job.error = "no memory"

    def killed(_data, file, **_kwargs):
        file.write('{"model_type": "arr')
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(json, "dump", killed)
        training._persist_failure_metadata(job)
    assert list((tmp_path / "failed").iterdir()) == []
    training._persist_failure_metadata(job)
    assert json.loads((tmp_path / "failed" / "metadata.json").read_text())["error"] == "no memory"


def test_damaged_models_are_not_benchmarked_with_the_others(tmp_path, monkeypatch):
    training = TrainingManager.__new__(TrainingManager)
    training.active_benchmark_job = None
    training.model_manager = ModelManager(str(tmp_path))
    monkeypatch.setattr(training, "_run_auto_benchmarks", lambda: None)
    save_model(tmp_path / "arrows", position(3.0), "", "mine")
    save_model(tmp_path / "arrows", position(3.0), REGRESSOR, "good")
    assert training.start_benchmark_all() == 1 and training._auto_benchmark_pending == [("arrows", "good")]
