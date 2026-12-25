"""Runs of readings that agree with each other, for the plausibility checker. Pure logic, no I/O.

``ReanchorTracker`` recognises a run of consistent readings below a stuck baseline. The plausibility checker feeds it every reverse-rejected value;
once ``required`` consecutive values agree (small spread, non-decreasing within
``tolerance``) the baseline is considered wrong and may be moved to the new value.
"""

from typing import List


class ReanchorTracker:
    def __init__(self, required: int, max_spread: float, tolerance: float) -> None:
        self.required = required
        self.max_spread = max_spread
        self.tolerance = tolerance
        self.values: List[float] = []

    def add(self, value: float) -> bool:
        """Record a reverse-rejected value; return True once the run is long enough."""
        if self.values:
            candidate = self.values + [value]
            spread_ok = max(candidate) - min(candidate) <= self.max_spread
            monotonic_ok = value >= self.values[-1] - self.tolerance
            self.values = candidate if (spread_ok and monotonic_ok) else [value]
        else:
            self.values = [value]
        return len(self.values) >= self.required

    def reset(self) -> None:
        self.values = []


class AgreeingSteps:
    """Readings in a row that fit each other like a running meter, while the first of them was too doubtful to count."""

    def __init__(self) -> None:
        self.values: List[float] = []

    def continued_by(self, value: float, max_fall: float, max_rise: float) -> bool:
        """Whether the value fits the last one of a run. False without a run."""
        return bool(self.values) and -max_fall - 1e-9 <= value - self.values[-1] <= max_rise + 1e-9

    def add(self, value: float, max_fall: float, max_rise: float) -> int:
        """Record a value, which starts a new run if it does not fit; return the length of the run."""
        self.values = [*self.values, value] if self.continued_by(value, max_fall, max_rise) else [value]
        return len(self.values)

    def reset(self) -> None:
        self.values = []
