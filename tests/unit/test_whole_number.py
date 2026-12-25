"""The whole number after normal operation and after a gap: right, or refused with a reason. All values are invented."""

import math

import pytest

from watermeter.position_utils import calculate_total
from watermeter.whole_number import find_whole_number

LIMITS = {"max_rate_per_reading": 0.15, "max_rate_per_hour": 1.5, "reverse_tolerance": 0.002}
MINUTES, DAYS = 5 / 60, 120.0  # hours


def wheels(text):
    return [None if c == "?" else int(c) for c in text]


@pytest.mark.parametrize(
    "shown, fraction, previous, hours, expected",
    [
        # Nothing has moved
        ("012", 0.34, 12.34, DAYS, 12),
        ("01?", 0.95, 12.95, DAYS, 12),
        ("01?", 0.9999, 13.0, DAYS, 12),  # dial noise at a whole number, also after a gap
        # One number is possible
        ("012", 0.4, 12.34, MINUTES, 12),
        ("013", 0.95, 12.9, MINUTES, 12),  # the wheel turns early
        ("012", 0.05, 12.95, MINUTES, 13),  # the wheel turns late
        ("01?", 0.05, 12.95, MINUTES, 13),
        ("???", 0.05, 12.95, MINUTES, 13),
        ("017", 0.5, 12.34, DAYS, 17),
        ("000", 0.01, 999.95, MINUTES, 1000),
        ("999", 0.01, 999.95, MINUTES, 1000),
        ("002", 0.5, 998.0, DAYS, 1002),
        # Several are possible: clear digits decide if the wheel cannot be turning
        ("013", 0.85, 12.8, DAYS, 13),
        ("013", 0.15, 12.1, DAYS, 13),
        ("013", 0.95, 12.9, DAYS, [12, 13]),
        ("01?", 0.95, 12.3, DAYS, [12, 13]),
        ("01?", 0.5, 12.3, DAYS, [12, 13]),
        ("0?2", 0.5, 12.3, DAYS, [12, 22]),
        # A small step back
        ("012", 0.34, 12.44, MINUTES, 12),
        ("01?", 0.95, 13.05, MINUTES, 12),
        ("000", 0.95, 0.05, MINUTES, -1),
        ("012", 0.97, 12.1, 6.0, [11, 12]),  # or use since then: not decided
        ("012", 0.45, 12.5, DAYS, 12),
        # None fits: the next higher one, or the digits as shown
        ("013", 0.9, 12.3, MINUTES, 12),
        ("015", 0.5, 12.3, MINUTES, 15),
        ("010", 0.5, 12.3, MINUTES, 10),
        ("015", 0.95, 12.3, MINUTES, []),
        ("04?", 0.5, 12.3, MINUTES, []),
        # The time is unknown, or the clock was wrong: counts as a day
        ("013", 0.95, 12.9, None, [12, 13]),
        ("013", 0.95, 12.9, -3.0, [12, 13]),
        # Dials only: the lowest number that is not a step back
        ("", 0.01, 0.95, MINUTES, 1),
        ("", 0.5, 0.4, DAYS, 0),
        ("", 0.4, 0.5, MINUTES, 0),
        ("", 0.4, 0.5, DAYS, 1),
    ],
)
def test_rules(shown, fraction, previous, hours, expected):
    result = find_whole_number(wheels(shown), fraction, previous, hours, LIMITS)
    if isinstance(expected, list):
        number, possible = result
        assert number is None and possible[:2] == expected
    else:
        assert result == (expected, [])


def last_wheel(value, turns_at):
    """The last wheel turns from ``turns_at - 0.03`` to ``turns_at + 0.03`` (1.0: exactly at zero) and reads NAN then."""
    number, fraction = divmod(value, 1)
    if fraction < 0.5 and turns_at + 0.03 > 1:  # the change that began before this zero
        number, fraction = number - 1, fraction + 1
    if abs(fraction - turns_at) < 0.03:
        return None
    return int(number + (fraction >= turns_at)) % 1000


def reading(value, turns_at, dial_count):
    shown = last_wheel(value, turns_at)
    number = math.floor(value) if shown is None else shown
    classes = [*str(number % 1000).zfill(3)]
    if shown is None:
        classes[2] = "NAN"
    result = {f"digit_{i + 1}": {"class": c, "confidence": 0.99} for i, c in enumerate(classes)}
    for i in range(dial_count):
        result[f"analog_{i + 1}"] = {"class": f"{round(value * 10 ** (i + 1), 6) % 10:.4f}", "confidence": 0.99}
    return result


@pytest.mark.parametrize("dial_count", [1, 2, 3, 4])
@pytest.mark.parametrize(
    "hours, uses, turning",
    [
        (MINUTES, [0, 0.0003, 0.02, 0.07, 0.15], [0.83, 0.87, 0.94, 1.0, 1.06, 1.13, 1.17]),
        (5.0, [0, 0.05, 0.3, 0.55, 0.75], [0.94, 1.0, 1.06]),
        (DAYS, [0, 0.0003, 0.1, 0.5, 0.95, 1.0, 1.05, 1.7, 3.3, 9.95, 10.0, 17.9], [0.94, 1.0, 1.06]),
    ],
)
def test_right_or_refused_for_all_wheel_positions(dial_count, hours, uses, turning):
    """Also across 999. ``turning`` is where the last wheel changes; after a gap it must do so within a tenth.

    Dials that stand where they stood count as no use, so a use of a whole number of m³ can go unnoticed (design D4).
    """
    config = {
        "images": {},
        "detection": {"digits": {"count": 3}, "analogs": {"count": dial_count}},
        "plausibility": LIMITS,
    }
    unit = 10**-dial_count
    accepted = total_count = 0
    for start in (12.0, 19.0, 99.0, 999.0):
        for hundredths in range(0, 100, 1):
            before = round(start + hundredths / 100, 4)
            previous = round(math.floor(before / unit + 1e-6) * unit, 4)
            for use in uses:
                value = round(before + use, 4)
                right = round(math.floor(value / unit + 1e-6) * unit, 4) % 1000
                for turns_at in turning:
                    total, raw = calculate_total(config, reading(value, turns_at, dial_count), previous, hours=hours)
                    total_count += 1
                    if total is None:
                        assert raw["findings"][-1]["kind"] in ("digit_ambiguous", "digit_contradicts")
                        continue
                    accepted += 1
                    if use > 0.9 and total == previous:
                        continue
                    assert total == pytest.approx(right, abs=1e-6), (before, use, turns_at, raw["notes"])
                    assert raw["rolled_over"] is (previous < 1000 <= value)
    assert accepted == total_count if hours == MINUTES else accepted > 0.5 * total_count


CONFIG = {"images": {}, "detection": {"digits": {"count": 3}, "analogs": {"count": 1}}, "plausibility": LIMITS}


def digit(cls, confidence=0.99, **fields):
    return {"class": cls, "confidence": confidence, **fields}


@pytest.mark.parametrize(
    "last, threshold, counts",
    [
        (digit("7", 0.41, digit="7"), 0.8, True),  # blurred by NAN only
        (digit("NAN", 0.58, digit="7"), 0.8, True),
        (digit("7", 0.95, digit=None), 0.8, False),
        (digit("7", 0.8), 0.8, True),  # no such field: the confidence decides
        (digit("7", 0.79), 0.8, False),
        (digit("7", 0.79), 0.95, False),
        (digit("7", 0.6), 0.5, True),
        (digit("NAN"), 0.8, False),
    ],
)
def test_which_digits_count(last, threshold, counts):
    """After a gap only the last digit tells 17.5 from the values before it."""
    config = {**CONFIG, "inference": {"confidence_threshold": threshold}}
    predictions = {"digit_1": digit("0"), "digit_2": digit("1"), "digit_3": last, "analog_1": {"class": "5.0"}}
    total, raw = calculate_total(config, predictions, 12.3, hours=DAYS)
    assert total == (17.5 if counts else None) and (not raw["unread"]) is counts


def test_ambiguous_note_names_the_digit_that_differs():
    predictions = {"digit_1": digit("0"), "digit_2": digit("NAN"), "digit_3": digit("2"), "analog_1": {"class": "5.0"}}
    _, raw = calculate_total(CONFIG, predictions, 12.3, hours=DAYS)
    (finding,) = raw["findings"]
    assert (finding["kind"], finding["position"], finding["possible"]) == ("digit_ambiguous", "digit_2", [12.5, 22.5])


def test_step_back_across_zero_stops_at_zero():
    predictions = {f"digit_{i}": digit("9") for i in (1, 2, 3)} | {"analog_1": {"class": "9.5"}}
    total, raw = calculate_total(CONFIG, predictions, 0.0, hours=MINUTES)
    assert (total, raw["raw_total"], raw["rolled_over"]) == (0.0, 0.0, False)
