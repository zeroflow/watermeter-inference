"""Runs of readings that agree with each other, for the plausibility checker. Pure logic, no I/O.

``ReanchorTracker`` recognises a run of consistent readings below a stuck baseline. The plausibility checker feeds it
every reverse-rejected value; once ``required`` consecutive values agree (small spread, non-decreasing within
``tolerance``) the baseline is considered wrong and may be moved to the new value.

One image read several times proves no more than once: a reading of the same image as the last one takes its place.
"""

from typing import List, Optional


class _Run:
    def __init__(self) -> None:
        self.values: List[float] = []
        self._image: Optional[str] = None  # id of the image of the last value

    def _before(self, image: Optional[str]) -> List[float]:
        """The values that a reading of this image is compared with."""
        return self.values[:-1] if image is not None and image == self._image else self.values

    def _keep(self, values: List[float], image: Optional[str]) -> None:
        self.values, self._image = values, image

    def reset(self) -> None:
        self._keep([], None)


class ReanchorTracker(_Run):
    def __init__(self, required: int, max_spread: float, tolerance: float) -> None:
        super().__init__()
        self.required = required
        self.max_spread = max_spread
        self.tolerance = tolerance

    def add(self, value: float, image: Optional[str] = None) -> bool:
        """Record a reverse-rejected value; return True once the run is long enough."""
        before = self._before(image)
        candidate = [*before, value]
        spread_ok = max(candidate) - min(candidate) <= self.max_spread
        monotonic_ok = not before or value >= before[-1] - self.tolerance
        self._keep(candidate if spread_ok and monotonic_ok else [value], image)
        return len(self.values) >= self.required


class AgreeingSteps(_Run):
    """Readings in a row that fit each other like a running meter, while the first of them was too doubtful to count."""

    def continued_by(self, value: float, max_fall: float, max_rise: float, image: Optional[str] = None) -> bool:
        """Whether the value fits the last one of a run. False without a run."""
        before = self._before(image) or self.values  # a run of this image alone goes on if the value still fits it
        return bool(before) and -max_fall - 1e-9 <= value - before[-1] <= max_rise + 1e-9

    def add(self, value: float, max_fall: float, max_rise: float, image: Optional[str] = None) -> int:
        """Record a value, which starts a new run if it does not fit; return the length of the run."""
        before = self._before(image)
        fits = bool(before) and self.continued_by(value, max_fall, max_rise, image)
        self._keep([*before, value] if fits else [value], image)
        return len(self.values)
