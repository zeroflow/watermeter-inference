"""The exported model has the weights of the best epoch, and the reported metrics belong to the same weights."""

import json
from pathlib import Path

import pytest
import torch

from watermeter import training_core, training_manager
from watermeter.training_manager import TrainingJob, TrainingManager

# Four images of one pixel. The weights of each epoch are chosen so that the second epoch is the best one.
IMAGES = torch.tensor([[1.0], [2.0], [3.0], [4.0]])


class ScriptedOptimizer:
    """Sets the weights of the next epoch instead of learning them, in place like a real optimizer."""

    def __init__(self, model, weights):
        self.model, self.weights = model, iter(weights)

    def zero_grad(self):
        pass

    def step(self):
        with torch.no_grad():
            self.model.weight.copy_(torch.tensor(next(self.weights)))


class NoScheduler:
    def step(self):
        pass

    def get_last_lr(self):
        return [0.001]


def classifier():
    """Accuracy per epoch 50 %, 100 %, 0 %: class 1 is right for all images."""
    model = torch.nn.Linear(1, 2, bias=False)
    labels = torch.tensor([1, 1, 1, 1])
    epochs = [[[1.0], [0.0]], [[0.0], [1.0]], [[2.0], [1.0]]]

    def accuracy():
        return 100 * (model(IMAGES).argmax(1) == labels).float().mean().item()

    return model, labels, epochs, torch.nn.CrossEntropyLoss(), accuracy


def regressor():
    model = torch.nn.Linear(1, 1, bias=False)
    labels = torch.sigmoid(IMAGES.squeeze(-1) * 0.5)
    epochs = [[[0.1]], [[0.5]], [[-3.0]]]

    def error():
        return (torch.sigmoid(model(IMAGES).squeeze(-1)) - labels).abs().mean().item()

    return model, labels, epochs, torch.nn.MSELoss(), error


@pytest.mark.parametrize(
    "model_type,mode,build", [("digits", "discrete", classifier), ("arrows", "continuous", regressor)]
)
def test_exported_model_and_metrics_are_those_of_the_best_epoch(monkeypatch, tmp_path, model_type, mode, build):
    model, labels, weights, criterion, measure = build()
    loader = [(IMAGES, labels)]
    job = TrainingJob("job", {"epochs": len(weights)})
    manager = TrainingManager.__new__(TrainingManager)
    manager._training_cancel_flag = training_manager.threading.Event()
    manager.model_manager = type("Models", (), {"refresh": lambda self: None})()

    result = manager._run_epoch_loop(
        job, model, loader, loader, ScriptedOptimizer(model, weights), NoScheduler(), criterion,
        torch.device("cpu"), len(weights), model_type, mode,
    )
    assert model.weight.tolist() == weights[-1], "the training itself goes on with the last weights"
    assert result["best_epoch"] == 1
    assert result["best_model_state"]["weight"].tolist() == weights[1]
    assert result["best_model_state"]["weight"].device.type == "cpu"

    exported = {}

    def export(model, _resolution, output_dir, name):
        exported["weight"], exported["metric"] = model.weight.tolist(), measure()
        output_dir.mkdir(parents=True)
        return output_dir / f"{name}.onnx", output_dir / f"{name}.xml"

    monkeypatch.setattr(training_core, "export_to_openvino", export)
    monkeypatch.setattr(training_manager, "Path", lambda path: tmp_path / str(path).lstrip("/"))
    manager._export_and_finalize(
        job, model, Path("/training"), model_type, "m", "arch", "Arch", 128, 42, len(weights), 16, 0.001, 1.0, mode,
        2, 2, ["0", "1"], 4, 4, result,
    )
    assert exported["weight"] == weights[1]
    metadata = json.loads((tmp_path / f"app/models/{model_type}/m/metadata.json").read_text())
    assert metadata["best_epoch"] == 2
    assert metadata["best_val_mae" if mode == "continuous" else "best_val_acc"] == pytest.approx(exported["metric"])


def test_copy_of_the_weights_is_independent_of_the_model():
    model = torch.nn.Sequential(torch.nn.Linear(2, 2), torch.nn.BatchNorm1d(2))
    before = {name: tensor.clone() for name, tensor in model.state_dict().items()}
    copy = training_core.copy_weights(model)
    model(torch.ones(3, 2))  # changes the statistics of the batch norm
    with torch.no_grad():
        model[0].weight.add_(1)
    assert copy.keys() == before.keys()
    assert all(torch.equal(copy[name], before[name]) for name in before)
