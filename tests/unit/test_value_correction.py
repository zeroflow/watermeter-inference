"""Correction of an unsure dial by the dial before it (correction.py), and the top-K logic it needs.

The last value is no reason for a correction, so a wrong one is noticed as soon as without it. All values are invented.
"""

import random

import numpy as np
import pytest

from tests.unit import reading_scenarios
from tests.unit.reading_scenarios import dials, digits, predictions
from tests.unit.test_published_value import run, usage
from tests.unit.test_reading_after_gap import problem
from watermeter.correction import CorrectionEngine

# ---------------------------------------------------------------------------
# Standalone predict / predict_detailed implementations for testing.
#
# We cannot import Classifier from watermeter.inference because the module
# has side effects (reads config.yaml, initialises OpenVINO) that fail on
# the host.  Instead we replicate the tiny algorithm here so we can verify
# correctness of the softmax + top-K logic without any heavyweight deps.
# ---------------------------------------------------------------------------

def _predict(classes, logits):
    """Replicate Classifier.predict() logic on raw logits."""
    logits = logits - logits.max()
    probs = np.exp(logits) / np.exp(logits).sum()
    idx = probs.argmax()
    return {'class': classes[idx], 'confidence': float(probs[idx])}


def _predict_detailed(classes, logits, top_k=3):
    """Replicate Classifier.predict_detailed() logic on raw logits."""
    logits = logits - logits.max()
    probs = np.exp(logits) / np.exp(logits).sum()
    k = min(top_k, len(classes))
    top_indices = probs.argsort()[::-1][:k]
    return [
        {'class': classes[idx], 'confidence': float(probs[idx])}
        for idx in top_indices
    ]


# ---------------------------------------------------------------------------
# TestPredictDetailed
# ---------------------------------------------------------------------------

class TestPredictDetailed:
    """Tests for predict_detailed() softmax + top-K logic.

    NOTE: These tests verify the algorithm logic in isolation using standalone
    _predict / _predict_detailed functions, NOT the actual Classifier class from
    watermeter.inference (which has OpenVINO dependencies unavailable on host).
    They validate the mathematical correctness of softmax + top-K, but do not
    test the real Classifier.predict_detailed() implementation.
    """

    DIGIT_CLASSES = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9', 'NAN']

    # Logits: class '5' (idx 5) highest, '3' (idx 3) second, '7' (idx 7) third
    DIGIT_LOGITS = np.array(
        [0.1, 0.2, 0.3, 1.5, 0.4, 2.0, 0.15, 1.2, 0.05, 0.1, -0.5],
        dtype=np.float32,
    )

    def test_predict_detailed_returns_top_k(self):
        """predict_detailed returns K entries sorted by confidence descending."""
        results = _predict_detailed(self.DIGIT_CLASSES, self.DIGIT_LOGITS, top_k=3)

        assert len(results) == 3
        # Confidences must be in descending order
        confs = [r['confidence'] for r in results]
        assert confs == sorted(confs, reverse=True)

        # Top-1 should be class '5' (index 5, highest logit=2.0)
        assert results[0]['class'] == '5'
        # Top-2 should be class '3' (index 3, logit=1.5)
        assert results[1]['class'] == '3'
        # Top-3 should be class '7' (index 7, logit=1.2)
        assert results[2]['class'] == '7'

    def test_predict_detailed_top1_matches_predict(self):
        """predict_detailed()[0] matches predict() output."""
        detailed = _predict_detailed(self.DIGIT_CLASSES, self.DIGIT_LOGITS, top_k=3)
        single = _predict(self.DIGIT_CLASSES, self.DIGIT_LOGITS)

        assert detailed[0]['class'] == single['class']
        assert abs(detailed[0]['confidence'] - single['confidence']) < 1e-6

    def test_predict_detailed_confidences_sum_lte_1(self):
        """Top-K confidences are softmax probabilities and must sum to <= 1.0."""
        results = _predict_detailed(self.DIGIT_CLASSES, self.DIGIT_LOGITS, top_k=5)

        total = sum(r['confidence'] for r in results)
        assert total <= 1.0 + 1e-7  # Allow floating point epsilon


# ----- One reading -----

CONFIG = {"images": {"process_separate": False}, "detection": {"digits": {"count": 3}, "analogs": {"count": 4}}}


def correct(result, **settings):
    """The corrected positions with their new class."""
    before = {position: prediction["class"] for position, prediction in result.items()}
    texts = CorrectionEngine({**CONFIG, "correction": {"enabled": True, **settings}}).correct_predictions(result)
    changed = {p: r["class"] for p, r in result.items() if r["class"] != before[p]}
    assert len(texts) == len(changed)
    return changed


def reading(needles, unsure, bin_width=None):
    """A reading of 012 and these dials. ``unsure``: alternative classes by position, each with a confidence of 0.3."""
    top_k = {p: [{"class": c, "confidence": 0.3} for c in classes] for p, classes in unsure.items()}
    result = predictions(("0", "1", "2"), needles, confidence=dict.fromkeys(unsure, 0.4), top_k=top_k)
    for prediction in result.values():
        if prediction["model"] == "arrows" and bin_width:
            prediction["bin_width"] = bin_width
    return result


FLIPPED = ("3.2", "7.0", "0.0", "0.0")  # the first dial says that the second one stands at 2


@pytest.mark.parametrize("bin_width", [None, 0.1, 0.2])
def test_unsure_dial_that_contradicts_the_one_before_is_corrected(bin_width):
    result = reading(FLIPPED, {"analog_2": ["7.1", "2.0"]}, bin_width)
    assert correct(result) == {"analog_2": "2.0"}
    corrected = result["analog_2"]
    assert (corrected["corrected_from"], corrected["corrected_confidence"], corrected["confidence"]) == ("7.0", 0.4, 0.3)


@pytest.mark.parametrize("value", [12.3456, 12.0004, 12.9996, 12.5, 12.0501, 12.4999])
def test_dials_that_fit_together_are_never_changed(value):
    unsure = {f"analog_{i}": [f"{n / 2:.1f}" for n in range(20)] for i in (1, 2, 3, 4)}
    result = reading(dials(value), unsure)
    assert correct(result, cross_arrow_confidence_gate=0, max_corrections_per_reading=7) == {}


@pytest.mark.parametrize("position", ["digit_1", "digit_2", "digit_3", "analog_1"])
def test_digits_and_the_first_dial_have_no_dial_before_them(position):
    others = [str(i) for i in range(10)]
    assert correct(reading(("7.0", "0.0", "0.0", "0.0"), {position: others}), cross_arrow_confidence_gate=0) == {}


@pytest.mark.parametrize("bin_width", [0.5, 1.0])
def test_dials_read_in_coarse_steps_prove_nothing(bin_width):
    """A 3 can be anything up to 4, so every position of the next dial fits."""
    assert correct(reading(("3.0", "7.0", "0.0", "0.0"), {"analog_2": ["2.0"]}, bin_width)) == {}


@pytest.mark.parametrize(
    "settings",
    [
        {"enabled": False},
        {"confidence_threshold": 0.4},
        {"min_alternative_confidence": 0.31},
        {"cross_arrow_confidence_gate": 0.995},
        {"max_corrections_per_reading": 0},
    ],
)
def test_settings_that_prevent_it(settings):
    assert correct(reading(FLIPPED, {"analog_2": ["2.0"]}), **settings) == {}


@pytest.mark.parametrize("agreement", [1, 2, 4])
def test_old_settings_have_no_effect(agreement):
    result = reading(FLIPPED, {"analog_2": ["2.0"]})
    assert correct(result, min_signal_agreement=agreement, rate_tolerance_factor=9.0) == {"analog_2": "2.0"}


def test_no_alternative_and_missing_positions():
    assert correct(reading(FLIPPED, {"analog_2": ["7.1", "NAN"]})) == {}
    assert correct(reading(("3.2", None, "7.0", "0.0"), {"analog_3": ["2.0"]})) == {}


def test_corrected_dial_counts_for_the_next_one_only_if_it_passes_the_gate():
    needles, unsure = ("3.2", "7.4", "9.0", "0.0"), {"analog_2": ["2.4"], "analog_3": ["4.0"]}
    assert correct(reading(needles, unsure)) == {"analog_2": "2.4"}
    assert correct(reading(needles, unsure), cross_arrow_confidence_gate=0.3) == {"analog_2": "2.4", "analog_3": "4.0"}
    limited = {"cross_arrow_confidence_gate": 0.3, "max_corrections_per_reading": 1}
    assert correct(reading(needles, unsure), **limited) == {"analog_2": "2.4"}


# ----- Whole sequences on the real service -----

STEPS = {"continuous": None, "tenths": 0.1, "whole": 1.0}


def recognised(value, kind, unsure=(), alternatives=None):
    """What the recognition gives for a meter value. An unsure position names the next higher class as alternative."""
    step = STEPS[kind]
    needles = dials(value)
    if step:
        needles = [f"{int(round(float(n) / step, 6)) * step:.1f}" for n in needles]
    result = predictions(digits(value), needles)
    for position, prediction in result.items():
        if prediction["model"] == "digits":
            prediction["digit"] = prediction["class"]
        elif step:
            prediction["bin_width"] = step
        if position in unsure:
            digit = prediction["model"] == "digits"
            higher = str((int(prediction["class"]) + 1) % 10) if digit else f"{(float(prediction['class']) + 1) % 10:.1f}"
            rest = 0.1 if digit else 0.35
            prediction["confidence"] = 0.6
            prediction["top_k"] = [{"class": prediction["class"], "confidence": 0.6}, {"class": higher, "confidence": rest}]
        if position in (alternatives or {}):
            shown, right = alternatives[position]
            prediction.update({"class": shown, "confidence": 0.5})
            prediction["top_k"] = [{"class": shown, "confidence": 0.5}, {"class": right, "confidence": 0.4}]
    return result


def play(tmp_path, monkeypatch, start, frames, correction, after=300):
    """(published value, problem) after every frame."""
    seen = []

    async def scenario(b):
        await b.start(start)
        for frame in frames:
            with monkeypatch.context() as patch:
                patch.setattr(reading_scenarios, "predictions", lambda *_, **__: frame)
                await b.read(after=after)
            seen.append((usage(b), problem(b)))

    folder = tmp_path / f"{correction}"
    folder.mkdir()
    # 1 is the setting that corrected most
    with monkeypatch.context() as patches:  # the bench undoes what it is given
        run(folder, patches, scenario, correction={"enabled": correction, "min_signal_agreement": 1})
    return seen


@pytest.mark.parametrize("kind", STEPS)
@pytest.mark.parametrize("share", [1.0, 0.3], ids=["all unsure", "some unsure"])
@pytest.mark.parametrize("too_high, position", [(1.0, "digit_3"), (0.1, "analog_1")])
def test_wrong_value_is_noticed_as_soon_as_without_the_correction(
    tmp_path, monkeypatch, kind, share, too_high, position
):
    rng = random.Random(4)
    wrong = [round(12.34 + too_high + 0.004 * i, 4) for i in range(5)]  # enough history for a flow rate
    right = [round(12.36 + 0.004 * i, 4) for i in range(40)]

    def frames():
        rng.seed(4)
        return [recognised(v, kind) for v in wrong] + [
            recognised(v, kind, unsure=[position] if rng.random() < share else []) for v in right
        ]

    start = round(12.34 + too_high - 0.004, 4)
    off = play(tmp_path, monkeypatch, start, frames(), False)
    on = play(tmp_path, monkeypatch, start, frames(), True)
    assert on == off
    assert any(p or value < wrong[0] - too_high / 2 for value, p in on), "never noticed"


@pytest.mark.parametrize("kind", STEPS)
def test_noisy_right_readings_with_a_right_value(tmp_path, monkeypatch, kind):
    """Right readings stay right: the correction only touches the dials that contradict the one before."""
    values = [round(12.34 + 0.004 * i, 4) for i in range(100)]
    positions = [f"digit_{i}" for i in (1, 2, 3)] + [f"analog_{i}" for i in (1, 2, 3, 4)]

    def frames():
        rng = random.Random(7)
        return [recognised(v, kind, unsure=[p for p in positions if rng.random() < 0.4]) for v in values]

    off = play(tmp_path, monkeypatch, 12.336, frames(), False)
    assert play(tmp_path, monkeypatch, 12.336, frames(), True) == off


def test_what_the_correction_is_still_good_for(tmp_path, monkeypatch):
    """The second dial is unsure and read from the wrong end of the needle in every third reading."""
    values = [round(12.32 + 0.001 * i, 4) for i in range(12)]

    def frames():
        return [
            recognised(v, "tenths", alternatives={"analog_2": (f"{(float(dials(v)[1]) + 5) % 10:.1f}", dials(v)[1][:3])})
            if i % 3 == 2
            else recognised(v, "tenths")
            for i, v in enumerate(values)
        ]

    def errors(correction):
        shown = play(tmp_path, monkeypatch, 12.319, frames(), correction)
        return sum(abs(value - true) > 0.005 for (value, _), true in zip(shown, values))

    assert errors(False) > 0 and errors(True) == 0
