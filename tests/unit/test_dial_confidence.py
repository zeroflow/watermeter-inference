"""The confidence of a regression dial model says how much its result moves when the image is shifted a little."""

import math

import cv2
import numpy as np
import pytest

from watermeter import inference
from watermeter.mislabel_detector import scan_mislabeled

SIZE = 100


class _Compiled:
    """Gives the listed dial positions one after the other, and keeps what it was asked."""

    def __init__(self, positions):
        self._raw = [-math.log(10 / p - 1) for p in positions]
        self.inputs = []

    def output(self, index):
        return index

    def __call__(self, inputs):
        self.inputs.append(np.array(inputs[0]))
        return {0: np.array([[self._raw[len(self.inputs) - 1]]], dtype=np.float32)}


def regressor(*positions):
    result = inference.Regressor("/fake/model.xml", SIZE, "arrow_value", device="CPU")
    result.compiled = _Compiled(positions)
    return result


@pytest.fixture
def image(tmp_path):
    """A bright spot in the middle of a dark dial."""
    pixels = np.zeros((SIZE, SIZE, 3), np.uint8)
    pixels[45:55, 45:55] = 255
    path = tmp_path / "dial.png"
    cv2.imwrite(str(path), pixels)
    return path


METHODS = {
    "predict": lambda r, p: r.predict(str(p)),
    "predict_from_bytes": lambda r, p: r.predict_from_bytes(p.read_bytes()),
    "predict_detailed": lambda r, p: r.predict_detailed(str(p))[0],
    "predict_detailed_from_bytes": lambda r, p: r.predict_detailed_from_bytes(p.read_bytes())[0],
}


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize(
    "positions, value, confidence",
    [
        ((5.0, 5.02, 4.99, 5.0, 5.01), "5.0", 0.98),  # stable in the middle of the dial
        ((9.0, 9.02, 8.99, 9.0, 9.01), "9.0", 0.98),  # and the same elsewhere
        ((5.0, 5.1, 4.9, 5.5, 5.0), "5.0", 0.5),  # the largest change counts, not the mean
        ((9.0, 9.0, 9.0, 9.0, 8.5), "9.0", 0.5),
        ((9.9, 0.001, 9.9, 9.9, 9.9), "9.9", 0.899),  # across zero
        ((0.06, 9.96, 0.06, 0.06, 0.06), "0.1", 0.9),
        ((9.98, 0.02, 9.98, 9.98, 9.98), "9.9", 0.96),  # from the unrounded values, before the limit of 9.9
        ((2.0, 6.5, 2.0, 2.0, 2.0), "2.0", 0.0),  # never below 0
    ],
)
def test_confidence_is_the_largest_change_between_shifted_copies(image, method, positions, value, confidence):
    result = METHODS[method](regressor(*positions), image)
    assert result == {"class": value, "confidence": pytest.approx(confidence, abs=0.001)}


def test_the_copies_are_moved_by_three_percent_in_each_direction(image):
    model = regressor(5.0, 5.0, 5.0, 5.0, 5.0)
    model.predict(str(image))
    centres = []
    for tensor in model.compiled.inputs:
        assert tensor.shape == (1, 3, SIZE, SIZE)
        spot = tensor[0, 0] - tensor[0, 0].min()
        rows, columns = np.indices(spot.shape)
        centres.append(((columns * spot).sum() / spot.sum(), (rows * spot).sum() / spot.sum()))
    moved = [(round(x - centres[0][0], 2), round(y - centres[0][1], 2)) for x, y in centres[1:]]
    assert sorted(moved) == [(-3, 0), (0, -3), (0, 3), (3, 0)]


def test_a_result_that_is_not_a_number_is_not_confident(image):
    model = regressor(9.5, 9.5, 9.5, 9.5, 9.5)
    model.compiled._raw[2] = float("nan")
    assert model.predict(str(image))["confidence"] == 0.0


def test_mislabel_scan_runs_the_copies_only_for_suspects(tmp_path, monkeypatch, image):
    for label in ("5.0", "8.0"):
        folder = tmp_path / "arrows" / "ground_truth" / label
        folder.mkdir(parents=True)
        (folder / "a.jpg").write_bytes(image.read_bytes())
    model = regressor(5.1, *[5.1] * 5, 5.4)  # one run for 5.0, then one plus five for the suspect
    model.compiled._raw = [model.compiled._raw[0]] * 6 + [model.compiled._raw[6]]
    monkeypatch.setattr("watermeter.mislabel_detector.with_own_infer_request", lambda classifier: classifier)
    service = type("Service", (), {"get_classifier": lambda self, model_type: model})()
    monkeypatch.setattr("watermeter.mislabel_detector.get_inference_service", lambda: service)

    result = scan_mislabeled("arrows", tmp_path)
    assert (result["total_scanned"], result["total_suspects"]) == (2, 1)
    suspect = result["suspects"][0]
    assert (suspect["current_label"], suspect["predicted_label"]) == ("8.0", "5.1")
    assert suspect["confidence"] == pytest.approx(0.7, abs=0.001)
    assert len(model.compiled.inputs) == 7
