"""Correction of a dial that was read unsurely, by the dial before it (``correction.enabled``, off by default).

The last value is no reason for a correction. If it is wrong, it would turn right readings into the wrong value, and
nothing would notice the mistake any more. So only the image counts: two neighbouring dials show the same water. A
reading whose dials fit together is never changed. Digits are not corrected: whole_number.py already settles a digit
that is not clear, and a clear one is not overruled.
"""

import logging
import math
from typing import Dict, List, Optional

from .findings import note
from .position_utils import PAIR_INCONSISTENCY, arrow_pair_deviations, get_position_ids, resolve_arrows

logger = logging.getLogger(__name__)

COARSE_BIN = 0.5  # a dial read in steps this large does not show where the next one should stand


def _needle(prediction: Dict, cls: str) -> Optional[float]:
    """Position of the needle for a class of this prediction, None if the class is no position or too coarse."""
    bin_width = prediction.get("bin_width") or 0.0
    if bin_width >= COARSE_BIN:
        return None
    try:
        needle = float(cls)
    except (TypeError, ValueError):  # ERROR
        return None
    return (needle + bin_width / 2) % 10 if math.isfinite(needle) else None


def _fit(before: float, needle: float) -> bool:
    """Whether two neighbouring dials can show the same water."""
    pair = [before, needle]
    return arrow_pair_deviations(pair, resolve_arrows(pair))[0] <= PAIR_INCONSISTENCY


class CorrectionEngine:
    """Replaces an unsure dial that contradicts the dial before it by an alternative that fits."""

    def __init__(self, config: dict) -> None:
        self.config = config

    def _alternative(self, before: Dict, prediction: Dict, settings: Dict) -> Optional[Dict]:
        """The most probable alternative that fits the dial before, None if there is nothing to correct."""
        if prediction["confidence"] >= settings.get("confidence_threshold", 0.7):
            return None
        if before["confidence"] < settings.get("cross_arrow_confidence_gate", 0.8):
            return None
        reference = _needle(before, before["class"])
        needle = _needle(prediction, prediction["class"])
        if reference is None or needle is None or _fit(reference, needle):
            return None
        for alternative in prediction.get("top_k", [])[1:]:
            if alternative["confidence"] < settings.get("min_alternative_confidence", 0.05):
                continue
            other = _needle(prediction, alternative["class"])
            if other is not None and _fit(reference, other):
                return alternative
        return None

    def correct_predictions(self, predictions: Dict[str, Dict]) -> List[str]:
        """Correct the predictions in place. Returns one warning per correction."""
        settings = self.config.get("correction", {})
        if not settings.get("enabled", False):
            return []
        corrections: List[str] = []
        _, dials = get_position_ids(self.config)
        for before, position in zip(dials, dials[1:]):
            if len(corrections) >= settings.get("max_corrections_per_reading", 2):
                break
            if before not in predictions or position not in predictions:
                continue
            prediction = predictions[position]
            alternative = self._alternative(predictions[before], prediction, settings)
            if alternative is None:
                continue
            old_class, old_confidence = prediction["class"], prediction["confidence"]
            prediction.update(
                {
                    "class": alternative["class"],
                    "confidence": alternative["confidence"],
                    "corrected_from": old_class,
                    "corrected_confidence": old_confidence,
                }
            )
            msg = (
                f"Corrected {position}: {old_class}\u2192{alternative['class']} "
                f"(conf={old_confidence:.2f}\u2192{alternative['confidence']:.2f}), it contradicted {before}"
            )
            corrections.append(
                note(msg, "corrected", position=position, value=str(old_class), expected=str(alternative["class"]))
            )
            logger.info(msg)
        return corrections
