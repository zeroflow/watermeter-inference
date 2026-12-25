"""Which digit the classifier has read, next to its class: NAN takes nothing away from it."""

import numpy as np
import pytest

from tests.unit.test_arrow_bin_width import _Compiled, _jpeg_bytes
from watermeter import inference

DIGITS = [str(i) for i in range(10)] + ["NAN"]


def probabilities(**given):
    """``d3=0.4, nan=0.5``: the rest is spread over the other digits."""
    values = {("NAN" if k == "nan" else k[1:]): v for k, v in given.items()}
    others = [c for c in DIGITS if c not in values]
    rest = (1 - sum(values.values())) / len(others)
    return [values.get(c, rest) for c in DIGITS]


def classifier(probs, classes=DIGITS, tag="digit", **kwargs):
    model = inference.Classifier("/fake/model.xml", classes, 16, tag, device="CPU", **kwargs)
    model.compiled = _Compiled(np.log(np.array(probs) + 1e-12))
    return model


@pytest.mark.parametrize(
    "probs, cls, digit",
    [
        (probabilities(d3=0.98), "3", "3"),
        (probabilities(d3=0.41, nan=0.58), "NAN", "3"),  # a turning wheel
        (probabilities(d3=0.52, nan=0.47), "3", "3"),
        (probabilities(d3=0.5, d8=0.45), "3", None),  # two digits close together
        (probabilities(d3=0.3, d4=0.25, nan=0.44), "NAN", None),
        (probabilities(d3=0.09, nan=0.905), "NAN", None),  # a confident NAN leaves only noise
        (probabilities(d3=0.79, nan=0), "3", None),
        (probabilities(d3=0.81, nan=0), "3", "3"),
    ],
)
def test_digit_that_counts(probs, cls, digit):
    model = classifier(probs)
    result = model.predict_from_bytes(_jpeg_bytes())
    assert (result["class"], result["digit"]) == (cls, digit)
    assert result["confidence"] == pytest.approx(max(probs), abs=1e-4)
    first, *others = model.predict_detailed_from_bytes(_jpeg_bytes(), top_k=3)
    assert first == result and all("digit" not in other for other in others)


def test_model_without_the_class_nan():
    result = classifier([0.9] + [0.1 / 9] * 9, classes=DIGITS[:10]).predict_from_bytes(_jpeg_bytes())
    assert result["digit"] == "0"


def test_dials_have_no_digit():
    model = classifier([0.9] + [0.1 / 9] * 9, [f"{i}.0" for i in range(10)], "arrow_value", bin_width=1.0)
    assert "digit" not in model.predict_from_bytes(_jpeg_bytes())
