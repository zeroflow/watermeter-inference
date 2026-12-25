"""The whole number of a meter value, from the digit wheels, the dials and the last accepted value.

The last wheel starts to turn before the dials pass zero, or ends after it, and can stand between two digits. After
a long gap the dials do not say how often they went round. So a number is only taken if a single one is possible.
"""

import math

# A wheel shows the next or the previous number only while the first dial is this close to the change
ROLL_WINDOW = 0.2
# First dial at 9 or 0: the last wheel can be turning right now, so a clear digit does not prove the number
TURNING = 0.1
# Share of max_rate_per_hour that a household can draw for hours, not only for minutes
SUSTAINED_SHARE = 0.1
UNKNOWN_GAP_HOURS = 24.0

_EPS = 1e-9


def to_digits(number: int, count: int) -> list[int]:
    """What ``count`` wheels show for a number: 1000 is 000 on three wheels."""
    return [int(c) for c in str(number % 10**count).zfill(count)] if count else []


def wheel_at_rest(fraction: float) -> bool:
    """The first dial is far enough from zero that the last wheel cannot be turning."""
    return TURNING <= fraction < 1 - TURNING


def _matches(shown: list[int | None], number: int) -> bool:
    return all(s is None or s == d for s, d in zip(shown, to_digits(number, len(shown))))


def _fits(shown: list[int | None], number: int, fraction: float) -> bool:
    """Can the wheels look like this at ``number + fraction``? An unread digit (None) fits everything."""
    return (
        _matches(shown, number)
        or (fraction >= 1 - ROLL_WINDOW and _matches(shown, number + 1))
        or (fraction < ROLL_WINDOW and _matches(shown, number - 1))
    )


def find_whole_number(
    shown: list[int | None], fraction: float, previous: float, hours: float | None, limits: dict
) -> tuple[int | None, list[int]]:
    """The whole number (it goes on past the range of the meter), or None and the numbers that are all possible.

    None without possible numbers means that the digits contradict the previous value.

    ``hours`` is the time since ``previous`` was accepted; unknown or negative (a wrong clock) counts as a day.
    ``limits`` is the ``plausibility`` section. Whether the step itself is acceptable is not decided here.
    """
    span = 10 ** len(shown)  # limits can be infinite; nothing beyond the range of the meter can be told apart
    step = min(limits.get("max_rate_per_reading", 0.15), span)
    tolerance = min(limits.get("reverse_tolerance", 0.002), span)
    if hours is None or hours < 0:
        hours = UNKNOWN_GAP_HOURS
    reach = min(max(step, SUSTAINED_SHARE * limits.get("max_rate_per_hour", 1.5) * hours), span)

    def rise(number: int) -> float:
        return number + fraction - previous

    ahead = math.ceil(previous - tolerance - fraction - _EPS)  # the first number that is not a step back
    if rise(ahead) <= tolerance + _EPS and _fits(shown, ahead, fraction):
        return ahead, []  # nothing has moved

    last = min(math.floor(previous + reach - fraction + _EPS), ahead + span - 1)
    possible = [number for number in range(ahead, last + 1) if _fits(shown, number, fraction)]
    if possible and not shown:
        return possible[0], []  # a meter with dials only cannot show more

    back = ahead - 1
    if -rise(back) <= step + _EPS and _fits(shown, back, fraction):
        possible.insert(0, back)  # the last value may have been a little too high

    all_read = None not in shown
    at_rest = wheel_at_rest(fraction)
    if len(possible) > 1:
        exact = [number for number in possible if _matches(shown, number)] if all_read and at_rest else []
        return (exact[0], []) if exact else (None, possible)
    if possible:
        return possible[0], []
    if _fits(shown, ahead, fraction):
        return ahead, []
    if all_read and at_rest:
        return int("".join(map(str, shown))), []
    return None, []
