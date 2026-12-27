"""The clock of the host is wrong or moved: ages and flows must not depend on it. All meter values are invented."""

import ast
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.unit.reading_scenarios import Clock
from tests.unit.test_published_value import CONFIRM, UNSURE_DIALS, read, run, usage
from tests.unit.test_reading_after_gap import DAYS, HOURS
from tests.unit.test_repeated_image import health
from watermeter.elapsed import AcceptedAt, flow_seconds, reading_age
from watermeter.meter_state import MeterState

MINUTE = 60
CYCLIC = {"trigger": {"mode": "cyclic", "cyclic_interval": 300}}
START = datetime(2026, 1, 5, 12, 0)
PACKAGE = Path(__file__).resolve().parents[2] / "watermeter"


def stored(value, time):
    text = time.isoformat()
    return {"previous_value": value, "last_update_time": text, "published_value": value, "rate_history": []}


# ----- Health -----


def test_clock_ahead_at_the_start_then_corrected(tmp_path, monkeypatch):
    """Finding F8: the start seemed to lie in the future, so the grace period never ended."""

    async def scenario(b):
        Clock.set_wrong(2 * DAYS)
        b.restart()
        await b.start(12.3)
        await read(b, 12.3)
        Clock.set_wrong(-2 * DAYS)
        assert health(b).age_seconds == 0
        shown = datetime.fromisoformat(health(b).last_good_reading)
        assert shown == Clock.now().astimezone()  # not two days in the future
        Clock.advance(30 * MINUTE)
        assert not health(b).problem and health(b).age_seconds == 1800
        Clock.advance(MINUTE)
        result = health(b)
        assert result.reason == "reading_too_old" and "31 min" in result.message
        assert datetime.fromisoformat(result.last_good_reading) == shown
        await read(b, 12.3)
        assert not health(b).problem

    run(tmp_path, monkeypatch, scenario, **CYCLIC)


@pytest.mark.parametrize("jump", [3 * DAYS, -3 * DAYS, 2 * HOURS, -2 * HOURS])
def test_jump_after_an_accepted_reading(tmp_path, monkeypatch, jump):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        Clock.advance(MINUTE)
        Clock.set_wrong(jump)
        assert not health(b).problem and health(b).age_seconds == 60
        assert b.service.current_state["last_valid_reading_age_seconds"] == 60
        Clock.advance(30 * MINUTE)
        assert health(b).reason == "reading_too_old"

    run(tmp_path, monkeypatch, scenario, **CYCLIC)


def test_restart_with_an_old_time(tmp_path, monkeypatch):
    async def scenario(b):
        assert health(b).age_seconds == 2 * HOURS and not health(b).problem  # every start triggers a reading
        Clock.advance(5 * MINUTE)
        assert health(b).reason == "reading_too_old" and "2 h 5 min" in health(b).message

    run(tmp_path, monkeypatch, scenario, stored(12.3, START - timedelta(hours=2)), **CYCLIC)


def test_restart_with_a_future_time_counts_from_the_start(tmp_path, monkeypatch):
    async def scenario(b):
        assert health(b).age_seconds is None and health(b).last_good_reading is None
        Clock.advance(30 * MINUTE)
        assert not health(b).problem
        Clock.advance(MINUTE)
        assert health(b).reason == "reading_too_old" and "31 min" in health(b).message
        Clock.advance(2 * HOURS)  # past the stored time: it is still older than the start
        assert health(b).reason == "reading_too_old" and health(b).age_seconds is None

    run(tmp_path, monkeypatch, scenario, stored(12.3, START + timedelta(hours=2)), **CYCLIC)


def test_clock_that_is_set_right_after_the_start_gives_the_real_age(tmp_path, monkeypatch):
    """A host without a battery clock starts in the past until it reaches a time server."""

    async def scenario(b):
        assert health(b).age_seconds is None
        Clock.set_wrong(3 * HOURS)
        assert health(b).age_seconds == 2 * HOURS

    run(tmp_path, monkeypatch, scenario, stored(12.3, START + timedelta(hours=1)), **CYCLIC)


def test_reset_starts_the_age_again(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        Clock.advance(HOURS)
        assert health(b).problem
        await b.service.reset_previous_value()
        Clock.set_wrong(-DAYS)
        assert not health(b).problem and health(b).age_seconds is None
        Clock.advance(31 * MINUTE)
        assert health(b).reason == "reading_too_old" and "31 min" in health(b).message

    run(tmp_path, monkeypatch, scenario, **CYCLIC)


@pytest.mark.parametrize("jump", [0, 5 * DAYS, -5 * DAYS])
def test_step_that_waits_is_reported_after_the_same_time(tmp_path, monkeypatch, jump):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.4, after=25 * MINUTE)
        assert b.service.current_state["status"] == "waiting"
        Clock.set_wrong(jump)
        Clock.advance(30 * MINUTE)
        assert not health(b).problem
        Clock.advance(MINUTE)
        assert health(b).reason == "reading_too_old"

    run(tmp_path, monkeypatch, scenario, **CYCLIC)


@pytest.mark.parametrize("answer", ["reject", None])
def test_declined_reading_puts_the_known_age_back(tmp_path, monkeypatch, answer):
    async def scenario(b):
        await b.start(12.3)
        await b.read(dials=("3.1", "1.0", "0.0", "0.0"), **UNSURE_DIALS)
        assert b.service.current_state["status"] == "pending_confirmation"
        Clock.set_wrong(-3 * DAYS)
        await (b.answer(answer) if answer else b.time_out())
        assert health(b).age_seconds == 300
        Clock.advance(26 * MINUTE)
        assert health(b).reason == "reading_too_old"

    run(tmp_path, monkeypatch, scenario, **CYCLIC, **CONFIRM)


# ----- Judging a value -----


def test_catching_up_after_the_clock_was_set_back(tmp_path, monkeypatch):
    """Finding F18: until the old time was reached again, no higher value could be taken over."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        Clock.set_wrong(-2 * HOURS)
        await read(b, 12.5, times=6)
        assert usage(b) == 12.5

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("jump", [0, 3 * DAYS, -3 * DAYS])
def test_flow_and_reach_do_not_follow_a_jump(tmp_path, monkeypatch, jump):
    async def scenario(b):
        await b.start(12.3)
        Clock.set_wrong(jump)
        await read(b, 12.35, after=MINUTE)  # 3 m³ per hour
        assert b.service.current_state["status"] == "waiting"
        await read(b, 13.5, times=8)  # more than 45 minutes allow
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario)


def test_stored_time_in_the_future_counts_as_a_day(tmp_path, monkeypatch):
    async def scenario(b):
        await read(b, 20.5, times=6)
        assert usage(b) == 20.5  # 8.2 m³ in 24 h at up to 1.5 m³ per hour

    run(tmp_path, monkeypatch, scenario, stored(12.3, START + timedelta(days=2)))


def test_stored_time_in_the_past_counts(tmp_path, monkeypatch):
    async def scenario(b):
        await read(b, 20.5, times=8)
        assert usage(b) == 12.3 if b.sent() else True
        assert b.service.previous_value == 12.3

    run(tmp_path, monkeypatch, scenario, stored(12.3, START - timedelta(hours=2)))


# ----- The function itself -----


@pytest.fixture
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize(
    "accepted, now, seconds",
    [
        (datetime(2026, 3, 29, 1, 59), datetime(2026, 3, 29, 3, 1), 120),
        (datetime(2026, 10, 25, 1, 59), datetime(2026, 10, 25, 3, 1), 2 * HOURS + 120),
    ],
)
def test_daylight_saving_for_a_stored_time(berlin, monkeypatch, accepted, now, seconds):
    monkeypatch.setattr("watermeter.elapsed.datetime", Clock)
    monkeypatch.setattr(Clock, "current", now)
    state = MeterState()
    state.last_update_time = accepted
    assert reading_age(state) == pytest.approx(seconds, abs=1)
    assert flow_seconds(state) == pytest.approx(seconds, abs=1)


def test_no_value_has_no_age():
    assert reading_age(MeterState()) is None and flow_seconds(MeterState()) is None


def test_accepted_now_has_no_age_yet():
    state = MeterState()
    state.accepted_at = AcceptedAt.now()
    assert 0 <= reading_age(state) < 5
    assert json.dumps(state.last_update_time.isoformat())


def test_no_other_code_takes_the_time_of_the_value_from_the_clock():
    """Everything else asks elapsed.py: no subtraction has last_update_time or an age of the state in it."""
    names = {"last_update_time", "accepted_at", "started_at", "reset_at", "ready_since", "waiting_since"}
    names |= {"last_published_iso"}
    found = []
    for path in PACKAGE.rglob("*.py"):
        if path.name == "elapsed.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
                used = {getattr(n, "attr", getattr(n, "id", None)) for n in ast.walk(node)}
                if used & names:
                    found.append(f"{path.name}:{node.lineno}")
    assert found == []
