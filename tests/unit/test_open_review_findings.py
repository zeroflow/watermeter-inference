"""Findings of the production readiness review that are still open: R16 and F21 in docs/reviews/.

Each test shows what should happen and fails today. ``strict`` makes the suite fail as soon as one is fixed: remove
the mark then. All meter values are invented.
"""

import json

import pytest

from tests.unit import reading_scenarios
from tests.unit.reading_scenarios import dials
from tests.unit.test_published_value import run, usage
from tests.unit.test_reading_after_gap import problem
from watermeter.model_manager import ModelManager

# The last digit shows a clear 2, but part of the confidence went to "not readable"
UNSURE = {"confidence": {"digit_3": 0.6}, "top_k": {"digit_3": [{"class": "NAN", "confidence": 0.28}]}}
UNSURE["top_k"]["digit_3"].append({"class": "3", "confidence": 0.1})


@pytest.mark.parametrize(
    "correction",
    [False, pytest.param(True, marks=pytest.mark.xfail(strict=True, reason="R16: the correction hides a wrong value"))],
)
def test_value_that_is_1_m3_too_high_is_noticed(tmp_path, monkeypatch, correction):
    plain = reading_scenarios.predictions

    def as_recognised(*args, **kwargs):
        """The recognition also says which digit is clear; the 2 is, with 0.6 of the 0.7 that the digits share."""
        result = plain(*args, **kwargs)
        return {p: {**r, "digit": r["class"]} if r["model"] == "digits" else r for p, r in result.items()}

    monkeypatch.setattr(reading_scenarios, "predictions", as_recognised)

    async def scenario(b):
        await b.start(13.3)
        for i in range(5):
            await b.read(("0", "1", "3"), dials(13.3 + 0.01 * i))
        for i in range(20):  # the meter shows 12.34 and more
            await b.read(("0", "1", "2"), dials(12.34 + 0.004 * i), **UNSURE)
        assert problem(b) or usage(b) < 13

    run(tmp_path, monkeypatch, scenario, correction={"enabled": correction})


@pytest.mark.xfail(strict=True, reason="F21: metadata.json is written in place")
def test_interrupted_save_keeps_the_metadata_of_a_model(tmp_path, monkeypatch):
    """Without its metadata a regression dial model is loaded as a classifier and reads 0.0 on every dial."""
    manager = ModelManager(str(tmp_path))
    before = {"training_mode": "continuous"}
    assert manager.save_metadata("arrows", "dials_1", before)

    def killed(_data, file, **_kwargs):
        file.write('{"training_mode": "conti')
        raise OSError("interrupted")

    monkeypatch.setattr(json, "dump", killed)
    manager.save_metadata("arrows", "dials_1", {**before, "accuracy": 0.99})
    assert json.loads((tmp_path / "arrows" / "dials_1" / "metadata.json").read_text()) == before
