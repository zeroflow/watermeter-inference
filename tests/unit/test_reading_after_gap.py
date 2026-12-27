"""Whole readings with wheels that turn, digits that are not clear, and gaps. All meter values are invented."""

import pytest

from tests.unit.reading_scenarios import dials, digits
from tests.unit.test_published_value import read, run, usage

HOURS, DAYS = 3600, 86400
TURNING = ("0", "1", "NAN")


async def turning(b, value, shown=TURNING, times=1, **kwargs):
    for _ in range(times):
        await b.read(digits=shown, dials=dials(value), **kwargs)


def status_text(b):
    status = b.service.reading_view().status
    return " ".join([status.title, status.text, status.action, *(f"{i.title} {i.text}" for i in status.more)])


def problem(b):
    return b.service.refresh_health().problem


def test_about_one_cubic_metre_during_a_downtime(tmp_path, monkeypatch):
    async def scenario(b):
        await b.service.set_manual_value(12.9)
        await read(b, 13.95, after=5 * DAYS)
        await read(b, 13.95, times=11)
        assert usage(b) == b.service.previous_value == 12.9 and problem(b)
        text = status_text(b)
        assert "12.9500 and 13.9500 are both possible" in text and "D3" in text
        await read(b, 14.12, times=6)
        assert usage(b) == 14.12 and not problem(b)

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize(
    "before, value, shown, kind",
    [
        (12.3, 17.95, ("0", "1", "NAN"), "digit_ambiguous"),
        (18.3, 21.95, ("0", "2", "NAN"), "digit_ambiguous"),
    ],
)
def test_wheel_between_two_digits_after_a_downtime(tmp_path, monkeypatch, before, value, shown, kind):
    """Refused and reported while the wheel rests there; right after it has moved on, without the owner."""

    async def scenario(b):
        await b.start(before)
        await turning(b, value, shown, after=21 * DAYS)
        await turning(b, value, shown, times=575)
        assert usage(b) == before and problem(b)
        assert b.service.current_state["findings"][0]["kind"] == kind
        clear = round(value + 0.25, 4)
        await read(b, clear, times=5)
        assert usage(b) == before
        await read(b, clear)
        assert usage(b) == clear and not problem(b) and "last_reset" not in b.sent()[-1]

    run(tmp_path, monkeypatch, scenario)


def test_digits_that_contradict_the_last_value(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await turning(b, 40.5, ("0", "4", "NAN"))
        assert b.service.current_state["findings"][0]["kind"] == "digit_contradicts"
        view = b.service.reading_view().status
        assert view.title == "The last images gave no complete reading" and view.position == "digit_3"
        assert "D3 shows no clear digit" in view.text and "when the digit is clear" in view.text
        assert "If 12.3000 is wrong, enter the right one." in view.action
        await b.service.set_manual_value(40.5)
        await turning(b, 40.51, ("0", "4", "NAN"))
        assert usage(b) == 40.51

    run(tmp_path, monkeypatch, scenario)


def test_gap_without_use(tmp_path, monkeypatch):
    async def scenario(b):
        await b.service.set_manual_value(12.95)
        await turning(b, 12.95, after=21 * DAYS)
        assert b.service.current_state["last_rejected_value"] is None and b.service.consecutive_rejections == 0
        assert usage(b) == 12.95

    run(tmp_path, monkeypatch, scenario)


def test_standstill_at_a_whole_number(tmp_path, monkeypatch):
    async def scenario(b):
        await b.service.set_manual_value(12.999)
        await turning(b, 13.0)
        for _ in range(24):
            await turning(b, 12.9999, after=300)
            assert usage(b) == b.service.previous_value == 13.0
        await turning(b, 12.9999, after=5 * DAYS)
        assert usage(b) == 13.0

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("wheel", [12.86, 13.0, 13.14])
def test_no_reading_is_refused_while_the_wheel_turns(tmp_path, monkeypatch, wheel):
    """Every five minutes; the wheel changes early, exactly or late, and shows NAN in between."""

    async def scenario(b):
        await b.service.set_manual_value(12.7)
        for number in range(30):
            value = round(12.7 + number * 0.02, 4)
            shown = "NAN" if abs(value - wheel) < 0.03 else "2" if value < wheel else "3"
            await turning(b, value, ("0", "1", shown))
            assert usage(b) == value

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("in_between", ["unreadable", "contradicts", "camera"])
@pytest.mark.parametrize("before, value, after", [(12.3, 14.5, 2 * DAYS), (14.5, 12.3, 300)])
def test_unresolved_reading_does_not_end_the_run(tmp_path, monkeypatch, before, value, after, in_between):
    async def scenario(b):
        await b.start(before)
        await read(b, value, after=after)
        await read(b, value, times=2)
        if in_between == "camera":
            await b.fail("camera")
        elif in_between == "unreadable":
            await b.read(digits=("0", "ERROR", "2"), dials=dials(value))
        else:
            await turning(b, value, ("0", "7", "NAN"))
        await read(b, value, times=2)
        assert b.service.previous_value == before
        await read(b, value)
        assert b.service.previous_value == usage(b) == value

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("shown", ["8", "0"])
def test_digit_misread_for_eight_hours(tmp_path, monkeypatch, shown):
    async def scenario(b):
        await b.start(13.5)
        await read(b, 13.5, times=5)
        for _ in range(96):
            await turning(b, 13.5, ("0", "1", shown), confidence={"digit_3": 0.45})
            assert usage(b) == b.service.previous_value == 13.5
        await read(b, 13.5)
        assert usage(b) == 13.5

    run(tmp_path, monkeypatch, scenario)


def test_unclear_digit_does_not_stop_a_correction_by_the_dials(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.34)
        await read(b, 12.44)
        await turning(b, 12.34, ("0", "1", "2"), times=6, confidence={"digit_3": 0.5})
        assert b.service.previous_value == 12.34

    run(tmp_path, monkeypatch, scenario)


def test_correction_by_the_dials_while_the_wheel_turns(tmp_path, monkeypatch):
    """Refused readings make the time longer, but no second value possible: the correction comes as usual."""

    async def scenario(b):
        await b.service.set_manual_value(12.98)
        await turning(b, 13.08)
        for value in (12.98, 12.98, 12.99, 12.99):
            await turning(b, value)
        await turning(b, 13.0035, times=6, after=900)
        assert b.service.previous_value == 13.0035

    run(tmp_path, monkeypatch, scenario)


DIGITS_ONLY = {
    "detection": {
        "digits": {"count": 3, "rois": [{"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1}] * 3},
        "analogs": {},
    }
}


@pytest.mark.parametrize("before, value", [(13, 18), (18, 13)])
def test_unclear_digit_moves_nothing_on_a_meter_without_dials(tmp_path, monkeypatch, before, value):
    async def scenario(b):
        await b.service.set_manual_value(before)
        await b.read(digits=digits(value), dials=(), confidence={"digit_3": 0.45}, after=2 * DAYS)
        for _ in range(20):
            await b.read(digits=digits(value), dials=(), confidence={"digit_3": 0.45})
        assert b.service.previous_value == before
        for number in range(6):
            assert b.service.previous_value == before
            await b.read(digits=digits(value), dials=())
            await b.read(digits=digits(value), dials=(), confidence={"digit_3": 0.45})  # nor does it end the run
        assert b.service.previous_value == value

    run(tmp_path, monkeypatch, scenario, **DIGITS_ONLY)


def test_clock_that_was_ahead_counts_as_a_gap(tmp_path, monkeypatch):
    async def scenario(b):
        await b.service.set_manual_value(12.9)
        await turning(b, 12.95, ("0", "1", "3"), after=-HOURS)
        assert b.service.current_state["findings"][0]["kind"] == "digit_ambiguous" and usage(b) == 12.9

    run(tmp_path, monkeypatch, scenario)
