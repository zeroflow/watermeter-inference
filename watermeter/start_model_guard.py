"""What a misread digit can do to the last value while a start model reads the digits. Pure logic, no I/O.

A start model misreads the same digit in the same way every time, so readings that agree prove nothing. A digit is
wrong by at least 1 m³, a dial by a few tenths. So readings only move the value by less than ``MOST``.

The distance alone is not enough: a digit that is one too low comes back to the last value while water flows. Hence
the memory of such a run, and the question how much water can have flowed since the last value (``may_fall``).
"""

import math

MOST = 0.5  # m³, half of the smallest mistake of a digit


class StartModelGuard:
    """Refuses readings that a misread digit can explain. ``step`` is always the distance to the last value."""

    def __init__(self) -> None:
        self._run: float | None = None  # last step of readings that go on from one that was too low by a digit

    def reset(self) -> None:
        """Another value counts now."""
        self._run = None

    def refuses(self, step: float, has_dials: bool) -> bool:
        """Whether the reading cannot count, now or after any number of readings that agree."""
        goes_on = self._run is not None and abs(step - self._run) < MOST
        # Without dials the last digit is the smallest unit: one more is normal use and looks like a misread digit
        most_up = MOST if has_dials else 1 + MOST
        too_far = step <= -MOST or step >= most_up
        self._run = step if goes_on or step <= -MOST else None
        return too_far or goes_on

    @staticmethod
    def may_fall(step: float, hours: float, max_rate_per_hour: float) -> bool:
        """Whether a reading below the last value can only come from a dial.

        A digit that is one too low gives the same reading as soon as 1 m³ less the distance has flowed.
        """
        flow = max_rate_per_hour * hours
        return math.isfinite(flow) and flow < 1 - abs(step)
