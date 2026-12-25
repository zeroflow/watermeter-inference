"""The value Home Assistant gets: a small excess is held, a large one corrected, a new meter cycle announced.

Whole sequences on a real service. All meter values are invented.
"""

import asyncio
import json
from datetime import datetime

import jinja2
import pytest

from tests.unit.reading_scenarios import bench, dials, digits
from watermeter.meter_state import MeterState
from watermeter.mqtt_publisher import _HA_ENTITIES
from watermeter.persistence import StateStore
from watermeter.published_value import follow_accepted


def run(tmp_path, monkeypatch, scenario, state=None, **sections):
    if state is not None:
        (tmp_path / "state.json").write_text(json.dumps(state))

    async def start():
        with bench(tmp_path, monkeypatch, **sections) as b:
            await scenario(b)

    return asyncio.run(start())


async def read(b, *values, times=1, **kwargs):
    for value in values:
        for _ in range(times):
            await b.read(digits=digits(value), dials=dials(value), **kwargs)


async def accept(b, *values):
    """Read each value until it counts: at once, or with the third reading for a doubtful step.

    The first one is entered by hand if there is no value yet.
    """
    if b.service.previous_value is None:
        await b.start(values[0])
    for value in values:
        for _ in range(3):
            await read(b, value)
            if b.service.previous_value == value:
                break
        assert b.service.previous_value == value


def usage(b):
    return b.sent()[-1]["water_usage"]


def stored(tmp_path):
    return json.loads((tmp_path / "state.json").read_text())


def differs(b):
    status = b.service.reading_view().status
    items = [status, *status.more]
    return next((item for item in items if item.title == "Home Assistant shows another value"), None)


async def corrected(b, *before, to):
    """Accept the values ``before``, then six readings that move the baseline back to ``to``."""
    await accept(b, *before)
    await read(b, to, times=6)
    assert b.service.previous_value == to


# ----- Hold and correction -----


@pytest.mark.parametrize(
    "before, published",
    [
        ((12.34, 12.44), 12.44),
        ((12.34, 12.4, 12.4899), 12.4899),
        ((12.34, 12.4, 12.49), 12.49),  # exactly the limit; as floats the difference is above 0.15
        ((12.34, 12.4, 12.4901), 12.34),
        ((12.34, 12.4, 12.5, 12.6), 12.34),
    ],
)
def test_excess_is_held_up_to_the_limit(tmp_path, monkeypatch, before, published):
    async def scenario(b):
        await corrected(b, *before, to=12.34)
        message = b.sent()[-1]
        assert (message["water_usage"], message["water_usage_raw"]) == (published, 12.34)
        assert "last_reset" not in message
        assert (differs(b) is not None) is (published != 12.34)
        assert stored(tmp_path)["published_value"] == published

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("value", [0.34, 7.12, 12.34, 88.05, 312.7, 845.61])
def test_rounding_does_not_flip_the_limit(tmp_path, monkeypatch, value):
    async def scenario(b):
        await corrected(b, value, round(value + 0.07, 4), round(value + 0.15, 4), to=value)
        assert usage(b) == round(value + 0.15, 4)

    run(tmp_path, monkeypatch, scenario)


def test_limit_comes_from_the_config(tmp_path, monkeypatch):
    async def scenario(b):
        await corrected(b, 12.34, 12.39, to=12.34)
        assert usage(b) == 12.39
        await corrected(b, 12.4, 12.4501, to=12.34)
        assert usage(b) == 12.34

    run(tmp_path, monkeypatch, scenario, plausibility={"max_rate_per_reading": 0.1100})


def test_small_steps_back_add_up(tmp_path, monkeypatch):
    async def scenario(b):
        await corrected(b, 12.5, to=12.42)
        assert usage(b) == 12.5
        await read(b, 12.34, times=6)
        assert b.service.previous_value == usage(b) == 12.34

    run(tmp_path, monkeypatch, scenario)


def test_hold_ends_when_the_meter_has_caught_up(tmp_path, monkeypatch):
    async def scenario(b):
        await corrected(b, 12.34, 12.44, to=12.34)
        await read(b, 12.4)
        item = differs(b)
        assert usage(b) == 12.44 and "12.4400" in item.text and "12.4000" in item.text
        await read(b, 12.44)
        assert usage(b) == 12.44 and differs(b) is None
        await read(b, 12.45)
        assert usage(b) == 12.45 and differs(b) is None

    run(tmp_path, monkeypatch, scenario)


def test_restart_during_a_hold(tmp_path, monkeypatch):
    async def scenario(b):
        await corrected(b, 12.34, 12.44, to=12.34)
        b.restart()
        assert differs(b) is not None
        await read(b, 12.36)
        assert usage(b) == 12.44
        await read(b, 12.45)
        assert usage(b) == 12.45

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("connected", [True, False])
@pytest.mark.parametrize("value", [12.4399, 12.34, 10.0, 13.0])
def test_value_entered_by_hand_applies_at_once(tmp_path, monkeypatch, value, connected):
    async def scenario(b):
        await b.start(12.44)
        b.client.is_connected.return_value = connected
        await b.service.set_manual_value(value)
        assert stored(tmp_path)["published_value"] == value
        b.client.is_connected.return_value = True
        await read(b, value)
        assert usage(b) == value and "last_reset" not in b.sent()[-1]

    run(tmp_path, monkeypatch, scenario)


def test_reverse_flow(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.35)
        await read(b, 12.3, times=5)
        assert (b.service.previous_value, usage(b)) == (12.35, 12.35)
        await read(b, 12.3)
        assert (b.service.previous_value, usage(b)) == (12.3, 12.35)

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("unreadable", [False, True])
def test_refused_reading_changes_nothing_during_a_hold(tmp_path, monkeypatch, unreadable):
    async def scenario(b):
        await corrected(b, 12.34, 12.44, to=12.34)
        if unreadable:
            await b.read(digits=("0", "ERROR", "2"))
        else:
            await read(b, 90.5)
        message = b.sent()[-1]
        assert message["status"] == "rejected"
        assert (message["water_usage"], message["water_usage_raw"]) == (12.44, 12.34 if unreadable else 90.5)

    run(tmp_path, monkeypatch, scenario)


# ----- Update from the last release -----


def old_file(previous, published=None):
    state = {"previous_value": previous, "last_update_time": "2026-01-05T11:55:00", "rate_history": []}
    return state if published is None else {**state, "published_value": published}


@pytest.mark.parametrize("published, first", [(13.44, 12.341), (12.44, 12.44), (12.34, 12.341), (None, 12.341)])
def test_update_of_an_install_with_a_held_value(tmp_path, monkeypatch, published, first):
    async def scenario(b):
        await read(b, 90.0)  # refused: it must not change what Home Assistant has
        assert usage(b) == (published or 12.34)
        await read(b, 12.341)
        assert usage(b) == first and "last_reset" not in b.sent()[-1]

    run(tmp_path, monkeypatch, scenario, state=old_file(12.34, published))


def test_update_of_an_install_stuck_at_its_maximum(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(5.01)
        assert usage(b) == 5.01 and b.sent()[-1]["last_reset"]

    run(tmp_path, monkeypatch, scenario, state=old_file(5.0, 999.98))


# ----- New meter cycle -----


def test_rollover_and_restart(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(999.9)
        await read(b, 0.01)
        assert b.service.previous_value == 0.01 and b.service.current_state["status"] == "ok"
        message = b.sent()[-1]
        assert message["water_usage"] == 0.01
        cycle = message["last_reset"]
        assert datetime.fromisoformat(cycle).tzinfo is not None
        assert all("last_reset" not in m for m in b.sent()[:-1])
        assert stored(tmp_path)["last_reset"] == cycle
        await read(b, 0.02)
        b.restart()
        await read(b, 0.03)
        assert [m["last_reset"] for m in b.sent()[-2:]] == [cycle, cycle]
        assert usage(b) == 0.03

    run(tmp_path, monkeypatch, scenario)


def test_second_cycle_gets_a_new_time(tmp_path, monkeypatch):
    async def scenario(b):
        await b.service.set_manual_value(999.9)
        await read(b, 0.01)
        first = b.sent()[-1]["last_reset"]
        await b.service.set_manual_value(999.9)
        await read(b, 0.01)
        assert b.sent()[-1]["last_reset"] > first

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize(
    "digit_count, published, accepted, cycle",
    [
        (0, 0.9, 0.01, True),  # dials only: the range is 1 m³
        (0, 0.5, 0.0, False),  # exactly half
        (3, 999.9, 300.0, True),  # stuck at the maximum since a rollover
        (3, 900.0, 399.0, True),
        (3, 900.0, 400.0, False),  # exactly half: a correction
        (3, 899.0, 99.0, False),  # not from the top: a correction
        (5, 60000.0, 20000.0, False),
    ],
)
def test_rollover_depends_on_the_range_of_the_meter(digit_count, published, accepted, cycle):
    config = {"images": {"process_separate": True, "digits": ["d"] * digit_count, "arrows": ["a"]}, "plausibility": {}}
    state = MeterState()
    state.published_value = published
    follow_accepted(state, accepted, config)
    assert state.published_value == accepted and (state.last_reset is not None) is cycle


@pytest.mark.parametrize("wrong, right", [(712.5, 112.5), (612.5, 12.5), (812.5, 12.5)])
@pytest.mark.parametrize("by_hand", [False, True])
def test_correction_of_the_first_digit_is_not_a_rollover(tmp_path, monkeypatch, wrong, right, by_hand):
    async def scenario(b):
        await b.start(wrong)
        await (b.service.set_manual_value(right) if by_hand else read(b, right, times=6))
        message = b.sent()[-1]
        assert message["water_usage"] == right and "last_reset" not in message
        assert statistics_sum(*as_home_assistant_sees_it(b.sent())) == right - wrong

    run(tmp_path, monkeypatch, scenario)


def test_rollover_entered_by_hand(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(999.5)
        await b.service.set_manual_value(3.2)
        assert usage(b) == 3.2 and b.sent()[-1]["last_reset"]

    run(tmp_path, monkeypatch, scenario)


def test_rollover_while_water_runs(tmp_path, monkeypatch):
    """Every step counts at once, and the values before zero do not disturb the flow afterwards."""

    async def scenario(b):
        await b.start(999.9)
        for number in range(12):
            value = round((999.9 + number * 0.02) % 1000, 4)
            await read(b, value)
            assert usage(b) == b.service.previous_value == value
            assert b.service.current_state["last_rejected_value"] is None
        assert all(v < 1 for v, _ in b.service._rate_tracker.history)
        assert len({m.get("last_reset") for m in b.sent()}) == 2

    run(tmp_path, monkeypatch, scenario)


def test_rollover_during_a_downtime(tmp_path, monkeypatch):
    """The fall alone would not show it: the reading passed zero. The usual number of readings must agree."""

    async def scenario(b):
        await b.start(890.5)
        await read(b, 5.3, after=60 * 86400)
        assert usage(b) == 890.5 and "114.8000" in b.service.current_state["warnings"][0]
        await read(b, 5.3, times=5)
        assert usage(b) == 5.3 and b.sent()[-1]["last_reset"]
        assert "890.5000" in b.service.current_state["warnings"][0]

    run(tmp_path, monkeypatch, scenario)


def test_step_over_zero_by_mistake_is_one_cycle(tmp_path, monkeypatch):
    """The first dial is read 0.1 too far three times just before zero. The value waits at zero for the meter."""

    async def scenario(b):
        await b.start(999.95)
        for _ in range(3):
            assert usage(b) == 999.95
            await b.read(digits=("9", "9", "9"), dials=dials(0.05))
        cycle = b.sent()[-1]["last_reset"]
        await read(b, 999.95, times=6)
        assert (b.service.previous_value, usage(b)) == (0.0, 0.05)
        await read(b, 999.98, 0.02, 0.08)
        assert usage(b) == 0.08 and b.sent()[-1]["last_reset"] == cycle

    run(tmp_path, monkeypatch, scenario)


async def by_reading(b, value):
    await read(b, value, times=3)


async def by_hand(b, value):
    await b.service.set_manual_value(value)


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("enter", [by_reading, by_hand])
@pytest.mark.parametrize(
    "before, after, published, cycle",
    [
        (512.3, 0.3, 0.3, True),  # new meter
        (312.0, 0.3, 0.3, True),  # new meter, a fall of less than half the range
        (0.3, 0.2, 0.2, True),  # new meter within the limit: the cycle takes precedence over the hold
        (512.3, 512.32, 512.32, False),  # same meter
        (512.3, 511.3, 511.3, False),  # same meter after a wrong value
    ],
)
def test_reset(tmp_path, monkeypatch, enter, before, after, published, cycle, restart):
    async def scenario(b):
        await b.start(before)
        await b.service.reset_previous_value()
        assert stored(tmp_path)["previous_value"] is None and stored(tmp_path)["published_value"] == before
        if restart:
            b.restart()
        await enter(b, after)
        message = b.sent()[-1]
        assert message["water_usage"] == published and ("last_reset" in message) is cycle
        await read(b, round(after + 0.02, 4))
        assert b.sent()[-1].get("last_reset") == message.get("last_reset")

    run(tmp_path, monkeypatch, scenario)


def test_small_excess_is_held_after_a_reset_too(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.44)
        await b.service.reset_previous_value()
        await read(b, 12.34, times=3)
        assert usage(b) == 12.44 and "last_reset" not in b.sent()[-1]
        assert differs(b) is not None

    run(tmp_path, monkeypatch, scenario)


def test_cycle_that_could_not_be_sent_comes_after_the_reconnect(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(512.0)
        b.client.is_connected.return_value = False
        await b.service.reset_previous_value()
        await read(b, 0.3, times=3)
        assert usage(b) == 512.0
        b.restart()
        b.client.is_connected.return_value = True
        await read(b, 0.31)
        assert usage(b) == 0.31 and b.sent()[-1]["last_reset"]

    run(tmp_path, monkeypatch, scenario)


# ----- Confirmation -----

CONFIRM = {"confirmation": {"enabled": True}}
UNSURE_DIALS = {"confidence": {"analog_1": 0.5, "analog_2": 0.5}}
UNSURE = {"confidence": {"digit_3": 0.5, "digit_2": 0.5}}


@pytest.mark.parametrize(
    "answer, published, cycle",
    [("confirm", 0.3, True), ("correct:0.2", 0.2, True), ("correct:511.98", 511.98, False)],
)
def test_first_value_after_a_reset_waits_for_a_confirmation(tmp_path, monkeypatch, answer, published, cycle):
    async def scenario(b):
        await b.start(512.0)
        await b.service.reset_previous_value()
        await read(b, 0.3, times=3, **UNSURE_DIALS)
        assert b.service._pending_confirmation and usage(b) == 512.0
        await b.answer(answer)
        assert usage(b) == published and ("last_reset" in b.sent()[-1]) is cycle
        assert stored(tmp_path)["published_value"] == published
        assert ("last_reset" in stored(tmp_path)) is cycle

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


@pytest.mark.parametrize("answer, cycle", [("confirm", True), ("reject", False), ("correct:999.95", False)])
def test_rollover_waits_for_a_confirmation(tmp_path, monkeypatch, answer, cycle):
    async def scenario(b):
        await b.start(999.9)
        await read(b, 0.01, **UNSURE_DIALS)
        assert b.service._pending_confirmation and "last_reset" not in b.sent()[-1]
        await b.answer(answer)
        assert ("last_reset" in b.sent()[-1]) is cycle and usage(b) == {"confirm": 0.01, "reject": 999.9}.get(
            answer, 999.95
        )

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


@pytest.mark.parametrize("end", ["reject", "timeout"])
def test_declined_first_value_after_a_reset_forgets_nothing(tmp_path, monkeypatch, end):
    async def scenario(b):
        await b.start(512.0)
        await b.service.reset_previous_value()
        await read(b, 0.7, times=3, **UNSURE_DIALS)
        await (b.answer("reject") if end == "reject" else b.time_out())
        assert usage(b) == stored(tmp_path)["published_value"] == 512.0
        b.restart()
        await read(b, 0.3, times=3)
        assert usage(b) == 0.3 and b.sent()[-1]["last_reset"]

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


def test_slightly_lower_correction_in_home_assistant(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.34)
        await read(b, 12.43, **UNSURE)
        await b.answer("correct:12.33")
        assert usage(b) == stored(tmp_path)["published_value"] == 12.33

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


# ----- Statistics of Home Assistant -----


def statistics_sum(state_class, values):
    """The sum rule of homeassistant/components/sensor/recorder.py for an existing sensor.

    ``values``: (value, last_reset or None), the first one is where the statistics stand.
    """
    (start, reset), *rest = values
    old = new = start
    total = 0.0
    for value, last_reset in rest:
        if state_class == "total":
            cycle = last_reset is not None and last_reset != reset
        else:
            cycle = value < 0.9 * new
        if cycle:
            total += new - old
            old, reset = 0.0, last_reset
        new = value
    return round(total + new - old, 4)


@pytest.mark.parametrize(
    "values, increasing, total",
    [
        ((500, 500.1, 500), 0, 0),
        ((0.5, 0.6, 0.5), 0.6, 0),
        ((13, 18, 13), 18, 0),
        ((999.9, 0.01), 0.01, -999.89),
        ((512, 0.3), 0.3, -511.7),
        ((999.9, (0.01, "T1"), (0.11, "T1")), None, 0.11),
        ((512, (0.3, "T1")), None, 0.3),
        ((500, (500.1, "T0")), None, 500.1),  # why last_reset must be absent until the first cycle
    ],
)
def test_sum_rule_gives_the_table_of_the_design(values, increasing, total):
    pairs = [v if isinstance(v, tuple) else (v, None) for v in values]
    assert statistics_sum("total", pairs) == total
    if increasing is not None:
        assert statistics_sum("total_increasing", pairs) == increasing


def as_home_assistant_sees_it(messages, entity="water_usage"):
    """State class, and value and last_reset of each message, through the templates of the discovery."""
    config = next(e for e in _HA_ENTITIES if e["object_id"] == entity)
    template = jinja2.Environment(undefined=NoTruthTest).from_string(config["last_reset_value_template"])
    return config["state_class"], [(m[entity], template.render(value_json=m) or None) for m in messages]


class NoTruthTest(jinja2.Undefined):
    """Home Assistant logs a warning for each message whose template prints or tests a missing field."""

    def __bool__(self):
        raise AssertionError("a missing field was tested")

    __str__ = __bool__


@pytest.mark.parametrize(
    "steps, expected",
    [
        ([12.34, *[12.44] * 3, *[12.34] * 6], 0.1),  # held
        ([12.34, *[12.44] * 3, *[12.34] * 6, 12.4, 12.45], 0.11),  # and caught up
        ([12.34, 12.4, *[12.5] * 3, *[12.6] * 3, *[12.34] * 6, 12.35], 0.01),  # corrected
        ([999.9, 0.01, 0.02], 0.02),  # rollover: 0.1 up to the zero are not counted, never too much
        ([999.9, 0.01, "restart", 0.02], 0.02),
        ([512.0, "reset", 0.3, 0.3, 0.3, 0.31], 0.31),  # new meter
        ([512.3, "reset", 512.32, 512.32, 512.32], 0.02),  # same meter
        ([18.5, ("hand", 13.5)], -5),
    ],
)
def test_statistics_of_the_sent_messages(tmp_path, monkeypatch, steps, expected):
    async def scenario(b):
        await b.start(steps[0])
        for step in steps[1:]:
            if step == "restart":
                b.restart()
            elif step == "reset":
                await b.service.reset_previous_value()
            elif isinstance(step, tuple):
                await b.service.set_manual_value(step[1])
            else:
                await read(b, step)
        assert statistics_sum(*as_home_assistant_sees_it(b.sent())) == expected

    run(tmp_path, monkeypatch, scenario)


# ----- What the last release does with the new file -----


def test_file_after_a_reset_reads_as_a_first_start(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(512.0)
        await b.service.reset_previous_value()
        assert StateStore(str(tmp_path / "state.json")).load() == (None, None)

    run(tmp_path, monkeypatch, scenario)
