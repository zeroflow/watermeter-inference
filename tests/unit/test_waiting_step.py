"""Doubtful steps up wait until three readings in a row agree. All meter values are invented."""

from datetime import timedelta

import pytest

from tests.unit.reading_scenarios import Clock, dials
from tests.unit.test_published_value import CONFIRM, read, run, stored, usage
from tests.unit.test_reading_after_gap import DIGITS_ONLY, HOURS, problem, status_text

MINUTE = 60
INTERVALS = pytest.mark.parametrize("interval", [1 * MINUTE, 5 * MINUTE, 15 * MINUTE])


def cyclic(interval):
    return {"trigger": {"mode": "cyclic", "cyclic_interval": interval}}


def state(b):
    return b.service.current_state


def waits(b):
    """The reading waits: no fault, no rejection, and nothing has changed for Home Assistant."""
    if state(b)["status"] != "waiting":
        return False
    assert state(b)["pipeline_status"] == "OK" and state(b)["is_live"]
    assert b.sent()[-1]["status"] == "waiting" and b.sent()[-1]["consecutive_rejections"] == 0
    assert state(b)["last_rejected_value"] is None
    assert not problem(b) and b.service.reading_view().status.state == "check"
    return True


# ----- Errors of the first dial -----


@INTERVALS
@pytest.mark.parametrize("errors", [1, 2])
def test_misread_first_dial_changes_nothing(tmp_path, monkeypatch, interval, errors):
    async def scenario(b):
        await b.start(12.34)
        await read(b, 12.34, times=6, after=interval)
        for _ in range(errors):
            await read(b, 12.44, after=interval)
            assert waits(b) and b.sent()[-1]["water_usage_raw"] == 12.44
            assert b.service.previous_value == usage(b) == stored(tmp_path)["published_value"] == 12.34
        await read(b, 12.34, after=interval)
        assert b.service.previous_value == usage(b) == 12.34 and state(b)["status"] == "ok"

    run(tmp_path, monkeypatch, scenario, **cyclic(interval))


def test_misread_first_dial_while_water_flows(tmp_path, monkeypatch):
    """Every minute the error stands out. Every five minutes it does not: it is accepted, then corrected."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.32, after=MINUTE)
        await read(b, 12.44, after=MINUTE)
        assert waits(b)
        await read(b, 12.36, after=MINUTE)
        assert usage(b) == 12.36 and state(b)["status"] == "ok"

        await read(b, 12.38, 12.5)
        assert usage(b) == 12.5
        await read(b, 12.42, times=6)
        assert (b.service.previous_value, usage(b)) == (12.42, 12.5)
        await read(b, 12.51)
        assert usage(b) == 12.51

    run(tmp_path, monkeypatch, scenario)


# ----- Real use -----


@INTERVALS
@pytest.mark.parametrize("flow", [0.012, 0.3, 0.57])
def test_normal_use_counts_at_once(tmp_path, monkeypatch, interval, flow):
    async def scenario(b):
        value = 12.3
        await b.start(value)
        for _ in range(12):
            await read(b, value, after=interval)
            assert usage(b) == b.service.previous_value == value and state(b)["status"] in ("ok", "warning")
            value = round(value + flow * interval / HOURS, 4)

    run(tmp_path, monkeypatch, scenario, plausibility={"enable_leak_detection": False})


@pytest.mark.parametrize("interval, step", [(MINUTE, 0.03), (5 * MINUTE, 0.13), (15 * MINUTE, 0.1)])
def test_fast_flow_counts_with_the_third_reading(tmp_path, monkeypatch, interval, step):
    """1.8, 1.56 and, for the steps of exactly 0.1, 0.4 m³ per hour. The steps add up to more than one may be."""

    async def scenario(b):
        await b.start(12.75)
        await read(b, 12.75, times=20, after=interval)
        accepted = 12.75
        for number in range(1, 13):
            value = round(12.75 + number * step, 4)
            await read(b, value, after=interval)
            if number % 3:
                assert waits(b)
            else:
                assert state(b)["status"] == ("ok" if interval == 15 * MINUTE else "warning")
                accepted = value
            assert b.service.previous_value == usage(b) == accepted

    sections = {**cyclic(interval), "plausibility": {"enable_leak_detection": False}}
    run(tmp_path, monkeypatch, scenario, **sections)


def test_short_burst_counts_with_the_third_reading_too(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3, times=3, after=MINUTE)
        await read(b, 12.33, times=2, after=MINUTE)
        assert waits(b)
        await read(b, 12.33, after=MINUTE)
        assert usage(b) == 12.33

    run(tmp_path, monkeypatch, scenario)


def test_noise_between_two_quick_readings_does_not_wait(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3015, after=2)
        assert usage(b) == 12.3015

    run(tmp_path, monkeypatch, scenario)


def test_fast_flow_across_zero(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(999.95)
        await read(b, 999.95, times=5, after=MINUTE)
        await read(b, 999.98, 0.01, after=MINUTE)
        assert waits(b) and usage(b) == 999.95
        await read(b, 0.04, after=MINUTE)
        assert usage(b) == 0.04 and b.sent()[-1]["last_reset"]

    run(tmp_path, monkeypatch, scenario)


def test_meter_with_one_dial_moves_by_a_tenth(tmp_path, monkeypatch):
    roi = {"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1}
    detection = {"digits": {"count": 3, "rois": [roi] * 3}, "analogs": {"count": 1, "rois": [roi]}}

    async def scenario(b):
        await b.start(12.3)
        for number in range(5):
            value = round(12.3 + number / 10, 1)
            await b.read(dials=dials(value, 1))
            assert usage(b) == value

    run(tmp_path, monkeypatch, scenario, detection=detection)


def test_no_wait_without_the_limits(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.4, after=MINUTE)
        assert usage(b) == 12.4

    run(tmp_path, monkeypatch, scenario, plausibility={"enable_rate_limit": False})


# ----- What ends a wait -----


@pytest.mark.parametrize("other", ["unreadable", "lower", "same", "jump", "restart", "manual value"])
def test_wait_starts_again_after(tmp_path, monkeypatch, other):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.4, times=2)
        if other == "unreadable":
            await b.read(digits=("0", "ERROR", "2"), dials=dials(12.4))
        elif other == "restart":
            b.restart()
        elif other == "manual value":
            await b.service.set_manual_value(12.3)
        else:
            await read(b, {"lower": 12.2, "same": 12.3, "jump": 90.5}[other])
        await read(b, 12.4, times=2)
        assert state(b)["status"] == "waiting" and usage(b) == 12.3
        await read(b, 12.4)
        assert usage(b) == 12.4

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("kind", ["camera", "alignment", "recognition"])
def test_failure_without_a_reading_does_not_end_the_wait(tmp_path, monkeypatch, kind):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.4, times=2)
        await b.fail(kind)
        await read(b, 12.4)
        assert usage(b) == 12.4

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("before, value, after", [(12.3, 14.5, 48 * HOURS), (14.5, 12.3, 300)])
def test_waiting_step_ends_the_run_of_a_correction(tmp_path, monkeypatch, before, value, after):
    async def scenario(b):
        await b.start(before)
        await read(b, value, after=after)
        await read(b, value, times=4)
        await read(b, round(before + 0.1, 4))
        await read(b, value, times=5)
        assert b.service.previous_value == before
        await read(b, value)
        assert b.service.previous_value == value

    run(tmp_path, monkeypatch, scenario)


def test_unclear_digit_does_not_support_a_step(tmp_path, monkeypatch):
    async def scenario(b):
        await b.service.set_manual_value(13)
        for _ in range(4):
            await b.read(digits=("0", "1", "4"), dials=(), confidence={"digit_3": 0.45})
            assert usage(b) == 13
        await b.read(digits=("0", "1", "4"), dials=())
        await b.read(digits=("0", "1", "4"), dials=())
        assert usage(b) == 13
        await b.read(digits=("0", "1", "4"), dials=())
        assert usage(b) == 14

    run(tmp_path, monkeypatch, scenario, **DIGITS_ONLY, plausibility={"max_rate_per_reading": 1})


# ----- No problem by itself, but never silent for ever -----


@pytest.mark.parametrize("interval", [15 * MINUTE, HOURS])
def test_age_of_the_value_is_no_problem_during_a_usual_wait(tmp_path, monkeypatch, interval):
    """The third reading comes just after the limit of three intervals, and the health is checked every minute."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.4, times=2, after=interval)
        Clock.advance(interval)
        before = Clock.now()
        Clock.advance(30)
        assert not problem(b)
        assert b.service.last_update_time + timedelta(seconds=3 * interval) == before
        await read(b, 12.4, after=1)
        assert usage(b) == 12.4 and not problem(b)

    run(tmp_path, monkeypatch, scenario, **cyclic(interval))


@INTERVALS
def test_dial_that_never_agrees_is_reported(tmp_path, monkeypatch, interval):
    async def scenario(b):
        await b.start(12.3)
        first_problem = None
        for number in range(1, 41):
            await read(b, 12.4 if number % 2 else 12.5, after=interval)
            if first_problem is None and problem(b):
                first_problem = number
        limit = max(30 * MINUTE, 3 * interval)
        assert first_problem * interval <= limit + 2 * interval
        assert "No reading was accepted for" in b.service.refresh_health().message
        assert usage(b) == 12.3
        await read(b, 12.33)
        assert usage(b) == 12.33 and not problem(b)

    run(tmp_path, monkeypatch, scenario, **cyclic(interval), plausibility={"max_rate_per_reading": 0.25})


def test_unreadable_readings_between_waiting_ones_still_count(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        for _ in range(10):
            assert not problem(b)
            await read(b, 12.4, after=MINUTE)
            await b.read(digits=("0", "ERROR", "2"), after=MINUTE)
        assert b.service.refresh_health().reason == "rejected_repeatedly"

    run(tmp_path, monkeypatch, scenario)


def test_waiting_is_not_a_rejection_for_the_strictest_setting(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.4, times=2)
        assert waits(b)

    run(tmp_path, monkeypatch, scenario, health={"max_consecutive_rejections": 1})


# ----- Confirmation and texts -----


def test_question_comes_when_the_step_is_accepted(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3, times=20, after=MINUTE)
        unsure = {"confidence": {"analog_1": 0.5, "analog_2": 0.5}}
        await read(b, 12.34, after=MINUTE, **unsure)
        await read(b, 12.38, after=MINUTE, **unsure)
        assert waits(b) and not b.service._pending_confirmation and not b.sent()[-1]["confirmation_pending"]
        await read(b, 12.42, after=MINUTE)
        assert b.service._pending_confirmation["value"] == 12.42 and usage(b) == 12.3
        await b.answer("confirm")
        assert usage(b) == 12.42

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


def test_home_names_the_waiting_value(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.4)
        text = status_text(b)
        assert "12.4000 m³" in text and "12.3000 m³ still counts" in text and "2 more readings" in text
        await read(b, 12.4)
        assert "1 more reading " in status_text(b)
        b.restart()
        assert "12.4000" not in status_text(b)

    run(tmp_path, monkeypatch, scenario)


# ----- The runs that move a wrong baseline -----


def test_run_upwards_takes_the_lowest_value(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 14.503, after=48 * HOURS)
        await read(b, 14.504, 14.501, 14.5, 14.502, 14.505)
        assert b.service.previous_value == usage(b) == 14.5

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("before, value", [(12.3, 14.5), (14.5, 12.3)])
def test_setting_0_switches_both_runs_off(tmp_path, monkeypatch, before, value):
    async def scenario(b):
        await b.start(before)
        await read(b, value, after=48 * HOURS)
        await read(b, value, times=20)
        assert b.service.previous_value == usage(b) == before and problem(b)

    run(tmp_path, monkeypatch, scenario, plausibility={"reanchor_after": 0})
