"""Notices a calibration that does not fit, before it makes the value wrong.

A calibration can fit where the needle was seen and be wrong elsewhere. The dial then keeps contradicting the next
faster one, and ``calculate_total`` hides that up to a difference of 0.5. Kept in memory only: after a restart, or
with a new calibration, a few readings show again what still holds.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass, field

from .position_utils import expected_arrows, get_position_ids, resolve_arrows

logger = logging.getLogger(__name__)

RUN = 10  # readings in a row
# Good calibrations stayed below 0.15 in single readings, bad ones reached 0.2 on the first day; 0.5 is a wrong value
MISFIT = 0.2
CONTRADICTION = 0.35


@dataclass(frozen=True)
class Contradiction:
    """For the health result: names as on Home, the mean difference, and the place value of the dial."""

    dial: str
    neighbour: str
    difference: float
    step: str


@dataclass
class _Dial:
    last: deque = field(default_factory=lambda: deque(maxlen=RUN))  # readings minus what the next dial demands
    misfit: float | None = None  # mean of the latest run, kept until the next calibration
    contradiction: float | None = None

    def add(self, deviation: float) -> None:
        self.last.append(deviation)
        if len(self.last) < RUN:
            return
        mean = sum(self.last) / RUN
        if min(self.last) >= MISFIT or max(self.last) <= -MISFIT:
            self.misfit = mean
        if all(abs(d) >= CONTRADICTION for d in self.last):  # near 0.5 the direction changes with every reading
            self.contradiction = sum(abs(d) for d in self.last) / RUN
        elif all(abs(d) < CONTRADICTION for d in self.last):
            self.contradiction = None


class DialFit:
    """Runs of contradicting readings per dial. Nothing here raises: no reading may fail because of it."""

    def __init__(self) -> None:
        self._detector: object = None
        self._dials: dict[str, _Dial] = {}

    def observe(self, detector: object, config: dict, raw_values: dict) -> None:
        """Note one result of ``calculate_total``, read by ``detector``. Without all dials it is skipped."""
        try:
            self._observe(detector, config, raw_values)
        except Exception as e:
            logger.warning(f"Contradictions of the dials cannot be watched: {e}")
            self._dials = {}

    def _observe(self, detector: object, config: dict, raw_values: dict) -> None:
        if detector is not self._detector:
            self._detector, self._dials = detector, {}
        calibrated = self._calibrated(detector)
        dials = {rid: dial for rid, dial in self._dials.items() if rid in calibrated}  # a new dict: others read it
        self._dials = dials
        arrows = list(raw_values.get("arrows") or [])
        ids = get_position_ids(config)[1] if calibrated else []
        if not arrows or len(arrows) != len(ids) or not all(math.isfinite(a) for a in arrows):
            return
        for rid, arrow, demanded in zip(ids, arrows, expected_arrows(arrows, resolve_arrows(arrows))):
            if rid in calibrated:
                dial = dials.get(rid) or _Dial()
                dial.add((arrow - demanded + 5) % 10 - 5)
                self._dials = dials = {**dials, rid: dial}

    @staticmethod
    def _calibrated(detector: object) -> frozenset[str]:
        ids = getattr(detector, "calibrated_ids", None)
        return frozenset(ids) if isinstance(ids, list) else frozenset()

    def _current(self, detector: object) -> dict[str, _Dial]:
        """What is known about the calibration that reads now."""
        if detector is None or detector is not self._detector:
            return {}
        calibrated = self._calibrated(detector)
        return {rid: dial for rid, dial in sorted(self._dials.items()) if rid in calibrated}

    def misfit(self, detector: object) -> tuple[tuple[str, float], ...]:
        """Dials whose calibration does not fit, with the difference. Negative: read too low."""
        return tuple((rid, dial.misfit) for rid, dial in self._current(detector).items() if dial.misfit is not None)

    def contradiction(self, detector: object) -> Contradiction | None:
        """The slowest dial that contradicts so much that the value can become wrong."""
        for rid, dial in self._current(detector).items():
            if dial.contradiction is not None:
                n = int(rid.removeprefix("analog_"))
                return Contradiction(f"A{n}", f"A{n + 1}", round(dial.contradiction, 2), f"{10.0**-n:g}")
        return None
