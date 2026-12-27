"""A class folder without images, as bulk move and delete leave it, must not stop the training."""

import threading
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from PIL import Image

from watermeter.training_manager import BenchmarkJob, TrainingJob, TrainingManager


def add_images(folder, count):
    folder.mkdir(parents=True)
    for i in range(count):
        Image.new("RGB", (16, 16), (i * 20, 0, 0)).save(folder / f"{i}.jpg")


def manager():
    result = TrainingManager.__new__(TrainingManager)
    result._training_cancel_flag = result._benchmark_cancel_flag = threading.Event()
    return result


def load(folder, job=None):
    return manager()._load_training_data(
        job or TrainingJob("job", {}), folder, "digits", "discrete", 16, 4, torch.device("cpu")
    )


def test_empty_classes_are_left_out_and_the_others_are_numbered_without_gaps(tmp_path):
    for name in ("0", "2", "NAN"):
        add_images(tmp_path / name, 5)
    (tmp_path / "1").mkdir()
    (tmp_path / "3").mkdir()
    (tmp_path / "3" / ".hashes.json").write_text("{}")

    job = TrainingJob("job", {})
    train, val, count, names, weights, train_size, val_size = load(tmp_path, job)
    assert (count, names, len(weights)) == (3, ["0", "2", "NAN"], 3)
    assert (train_size, val_size) == (12, 3)
    for loader in (train, val):
        dataset = loader.dataset.dataset
        assert {(path.split("/")[-2], label) for path, label in dataset.samples} == {("0", 0), ("2", 1), ("NAN", 2)}
    assert any("1, 3" in line for line in job.logs), "the log names the classes that are missing in the model"


def test_no_images_at_all_is_an_understandable_error(tmp_path):
    (tmp_path / "1").mkdir()
    with pytest.raises(ValueError, match="No training images"):
        load(tmp_path)


def test_benchmark_uses_the_classes_of_the_model(tmp_path, monkeypatch):
    """Without this, a model trained without class 1 would be measured with shifted labels."""
    from watermeter import training_manager

    image = tmp_path / "2.jpg"
    Image.new("RGB", (16, 16)).save(image)
    monkeypatch.setattr(training_manager, "Path", lambda path: tmp_path if "ground_truth" in str(path) else path)

    class Compiled:
        def output(self, index):
            return "out"

        def __call__(self, images):
            return {"out": [np.array([0.0, 5.0, 0.0])]}

    core = SimpleNamespace(read_model=lambda path: None, compile_model=lambda model, device: Compiled())
    monkeypatch.setattr("openvino.Core", lambda: core)
    subject = manager()
    metadata = {"classes": ["0", "2", "NAN"], "resolution": 16}
    subject.model_manager = SimpleNamespace(get_model_metadata=lambda *args: metadata)
    subject._collect_benchmark_images = lambda path, model_type: {"2": [image]}
    result = subject._execute_benchmark(BenchmarkJob("job", "digits", "model"), image)
    assert result["accuracy"] == 100


def test_benchmark_of_a_regression_model_reports_no_confidence(tmp_path, monkeypatch):
    """It would take four more runs per image; the output of the model alone says nothing about it."""
    from watermeter import training_manager

    image = tmp_path / "5.0" / "a.jpg"
    image.parent.mkdir()
    Image.new("RGB", (16, 16)).save(image)
    monkeypatch.setattr(training_manager, "Path", lambda path: tmp_path if "ground_truth" in str(path) else path)

    class Compiled:
        def output(self, index):
            return "out"

        def __call__(self, images):
            return {"out": [np.array([0.0])]}

    core = SimpleNamespace(read_model=lambda path: None, compile_model=lambda model, device: Compiled())
    monkeypatch.setattr("openvino.Core", lambda: core)
    subject = manager()
    metadata = {"training_mode": "continuous", "resolution": 16}
    subject.model_manager = SimpleNamespace(get_model_metadata=lambda *args: metadata)
    subject._collect_benchmark_images = lambda path, model_type: {"5.0": [image]}
    result = subject._execute_benchmark(BenchmarkJob("job", "arrows", "model"), image)
    assert (result["mae"], result["accuracy"]) == (0.0, 100.0)
    assert not [key for key in result if "confidence" in key]
