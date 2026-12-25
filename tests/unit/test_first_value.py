"""Without a previous value a reading counts only if it is certain and repeats. All meter values are invented."""

import pytest

from tests.unit.reading_scenarios import dials, predictions
from tests.unit.test_published_value import CONFIRM, UNSURE_DIALS, read, run, stored, usage
from tests.unit.test_reading_after_gap import DIGITS_ONLY, HOURS, problem, status_text
from watermeter.position_utils import calculate_total

MINUTE = 60
CYCLIC = {"trigger": {"mode": "cyclic", "cyclic_interval": 300}}
ENTER = "nter the value of the meter on the Config page. That ends the wait at once."
UNCLEAR = {"digit_1": 0.38, "digit_2": 0.31, "digit_3": 0.22}


def state(b):
    return b.service.current_state


def nothing_counts(b):
    """No value, nothing for Home Assistant, and Home says how to go on."""
    assert b.service.previous_value is None and b.sent() == []
    assert ENTER in status_text(b), status_text(b)
    return True


async def black(b, times=1, **kwargs):
    for _ in range(times):
        await b.read(digits=("7", "1", "7"), dials=("2.0", "2.0", "2.0", "2.0"), confidence=UNCLEAR, **kwargs)


# ----- When it counts -----


@pytest.mark.parametrize("value", [0.34, 12.1, 12.34, 12.8999, 845.61])
def test_install_at_rest_counts_with_the_third_reading(tmp_path, monkeypatch, value):
    async def scenario(b):
        for missing in ("2 more readings", "1 more reading "):
            await read(b, value)
            assert state(b)["status"] == "waiting" and not problem(b) and nothing_counts(b)
            assert missing in status_text(b) and f"{value:.4f} m³" in status_text(b)
        await read(b, value)
        assert usage(b) == b.service.previous_value == stored(tmp_path)["previous_value"] == value
        assert state(b)["status"] == "ok" and len(b.sent()) == 1

    run(tmp_path, monkeypatch, scenario)


def test_value_that_rises_slowly_counts(tmp_path, monkeypatch):
    async def scenario(b):
        await read(b, 12.3, 12.32, 12.37)
        assert usage(b) == 12.37

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("limits", [{"enable_rate_limit": False}, {"reanchor_after": 0}])
def test_the_check_cannot_be_switched_off(tmp_path, monkeypatch, limits):
    async def scenario(b):
        await read(b, 12.3, times=2)
        assert nothing_counts(b)
        await read(b, 12.3)
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario, plausibility=limits)


# ----- When it does not -----


def test_black_images_then_good_ones(tmp_path, monkeypatch):
    async def scenario(b):
        await black(b, times=9, after=MINUTE)
        assert nothing_counts(b) and not problem(b)
        await black(b, after=MINUTE)
        assert b.service.refresh_health().reason == "rejected_repeatedly" and nothing_counts(b)
        await black(b, times=10)
        assert nothing_counts(b)
        await read(b, 12.3, times=2)
        assert nothing_counts(b)
        await read(b, 12.3)
        assert usage(b) == 12.3 and len(b.sent()) == 1 and not problem(b)

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("wrong", [712.34, 18.34, 12.44])
def test_one_clear_misread_then_good_ones(tmp_path, monkeypatch, wrong):
    async def scenario(b):
        await read(b, wrong)
        await read(b, 12.34, times=2)
        assert nothing_counts(b)
        await read(b, 12.34)
        assert [m["water_usage"] for m in b.sent()] == [12.34]

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("value", [12.0, 12.0999, 12.9, 13.95])
def test_turning_wheel(tmp_path, monkeypatch, value):
    async def scenario(b):
        await read(b, value, times=5)
        assert state(b)["status"] == "rejected" and nothing_counts(b) and not problem(b)
        assert state(b)["findings"][0]["kind"] == "first_value_unclear"
        assert b.service.reading_view().status.position == "digit_3" and "D3" in status_text(b)
        await read(b, value, times=5)
        assert problem(b) and nothing_counts(b)
        await b.start(13.95)
        assert not problem(b) and usage(b) == 13.95

    run(tmp_path, monkeypatch, scenario)


def test_wheel_shown_between_two_digits(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read(digits=("0", "1", "NAN"), dials=dials(12.95))
        assert state(b)["findings"][0]["kind"] == "digit_unresolved" and nothing_counts(b)

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("position", ["digit_1", "digit_3"])
def test_unclear_digit_is_named(tmp_path, monkeypatch, position):
    async def scenario(b):
        await b.read(dials=dials(12.3), confidence={position: 0.4})
        assert nothing_counts(b) and b.service.reading_view().status.position == position
        assert f"D{position[-1]} shows no clear digit" in status_text(b)

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("between", ["turning", "unclear", "unreadable"])
def test_reading_that_is_refused_ends_the_wait(tmp_path, monkeypatch, between):
    async def scenario(b):
        await read(b, 12.3, times=2)
        if between == "turning":
            await read(b, 12.95)
        elif between == "unclear":
            await black(b)
        else:
            await b.read(digits=("0", "ERROR", "2"))
        await read(b, 12.3, times=2)
        assert nothing_counts(b)
        await read(b, 12.3)
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("interval", [300, HOURS])
def test_readings_that_never_agree_are_reported(tmp_path, monkeypatch, interval):
    async def scenario(b):
        for number in range(20):
            await read(b, 12.3 + number % 2, after=interval)
            assert state(b)["status"] == "waiting" and b.service.previous_value is None
        assert b.service.refresh_health().reason == "reading_too_old"
        view = b.service.reading_view().status
        assert view.reason == "reading_too_old" and ENTER in view.action

    run(tmp_path, monkeypatch, scenario, trigger={"mode": "cyclic", "cyclic_interval": interval})


# ----- By hand, reset, restart -----


@pytest.mark.parametrize("before", ["nothing", "waiting", "refused"])
def test_value_entered_by_hand_ends_the_wait(tmp_path, monkeypatch, before):
    async def scenario(b):
        if before == "waiting":
            await read(b, 18.3, times=2)
        elif before == "refused":
            await read(b, 12.95)
        await b.start(12.95)
        assert usage(b) == 12.95
        await read(b, 90.5)
        assert state(b)["status"] == "rejected" and usage(b) == 12.95
        await read(b, 12.96)
        assert usage(b) == 12.96

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("after, cycle", [(0.3, True), (511.98, False), (512.3, False)])
def test_first_value_after_a_reset(tmp_path, monkeypatch, after, cycle):
    async def scenario(b):
        await b.start(512.0)
        await b.service.reset_previous_value()
        assert "three readings in a row" in status_text(b) and "without a comparison" not in status_text(b)
        count = len(b.sent())
        if after == 511.98:
            await read(b, after, times=3)
            assert b.service.previous_value is None  # refused: the wheel can be turning
            await b.start(after)
        else:
            await read(b, after, times=2)
            assert len(b.sent()) == count and b.service.previous_value is None
            await read(b, after)
        assert usage(b) == after and ("last_reset" in b.sent()[-1]) is cycle

    run(tmp_path, monkeypatch, scenario)


def test_restart_while_waiting_starts_again(tmp_path, monkeypatch):
    async def scenario(b):
        await read(b, 12.3, times=2)
        b.restart()
        await read(b, 12.3, times=2)
        assert nothing_counts(b) and not problem(b)
        await read(b, 12.3)
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario)


# ----- Other meters -----


def test_digits_only(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read(digits=("0", "1", "3"), dials=(), confidence={"digit_3": 0.45})
        assert nothing_counts(b) and "D3 shows no clear digit" in status_text(b)
        for _ in range(2):
            await b.read(digits=("0", "1", "3"), dials=())
            assert nothing_counts(b)
        await b.read(digits=("0", "1", "3"), dials=())
        assert usage(b) == 13

    run(tmp_path, monkeypatch, scenario, **DIGITS_ONLY)


def test_dials_only(tmp_path, monkeypatch):
    """Only read with separate images, and only with digit regions left in the config."""

    async def scenario(b):
        for _ in range(2):
            await b.read(digits=(), dials=dials(0.95))
            assert state(b)["status"] == "waiting" and nothing_counts(b)
        await b.read(digits=(), dials=dials(0.95))
        assert usage(b) == 0.95

    images = {"process_separate": True, "digits": [], "arrows": [f"analog_{i}" for i in (1, 2, 3, 4)]}
    run(tmp_path, monkeypatch, scenario, images=images)


# ----- Confirmation -----


@pytest.mark.parametrize("answer", ["confirm", "reject", "timeout"])
def test_question_comes_after_the_wait(tmp_path, monkeypatch, answer):
    async def scenario(b):
        await read(b, 12.3, times=2, **UNSURE_DIALS)
        assert not b.service._pending_confirmation and nothing_counts(b)
        await read(b, 12.3, **UNSURE_DIALS)
        assert b.service._pending_confirmation["value"] == 12.3 and b.sent() == []
        await (b.time_out() if answer == "timeout" else b.answer(answer))
        if answer == "confirm":
            assert usage(b) == 12.3
            return
        assert b.service.previous_value is None and b.sent() == []
        await read(b, 12.3, times=2)
        assert nothing_counts(b)
        await read(b, 12.3)
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


def test_the_calculation_without_a_previous_value_is_unchanged(tmp_path):
    """The one-shot mode and the correction engine use it: they have no earlier and no later reading."""
    config = {"images": {}, "detection": {"digits": {"count": 3}, "analogs": {"count": 4}}}
    total, raw = calculate_total(config, predictions(("0", "1", "3"), dials(13.95), {"digit_3": 0.3}))
    assert total == 13.95 and raw["notes"] == []
