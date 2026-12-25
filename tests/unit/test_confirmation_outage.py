"""A reading that waits for a confirmation: broker outages, restarts and everything that ends the waiting."""

import asyncio
import json

import pytest

from tests.unit.reading_scenarios import Clock, bench
from watermeter.watermeter_service import WatermeterService

REQUEST = "watermeter/confirmation_request"
ODD = {"dials": ("3.6", "0.1", "1.0", "0.0")}  # 12.4010, and the first two dials do not match
ENABLED = {"confirmation": {"enabled": True}}


def run(tmp_path, monkeypatch, scenario, **sections):
    async def start():
        with monkeypatch.context() as patches, bench(tmp_path, patches, **{**ENABLED, **sections}) as b:
            return await scenario(b)

    return asyncio.run(start())


def requests(b):
    return [json.loads(call.args[1]) for call in b.client.publish.call_args_list if call.args[0] == REQUEST]


async def connect(b, connected=True):
    b.client.is_connected.return_value = connected
    if connected:
        b.service._mqtt.on_connect(b.client, None, {}, 0, None)
        await b.settle()


def after_restart(tmp_path):
    """What a new process has: value, time, rate history and the value Home Assistant got."""
    service = WatermeterService(str(tmp_path / "config.yaml"))
    assert service._pending_confirmation is None
    return service.previous_value, service.last_update_time, service.rate_history, service._state.published_high_water


async def wait_offline(b):
    await b.read()
    await connect(b, False)
    await b.read(**ODD)


# ----- Broker outage -----


def test_request_is_sent_once_after_the_reconnect(tmp_path, monkeypatch):
    async def scenario(b):
        await wait_offline(b)
        timer = b.service._confirmation_timer
        assert timer.is_alive() and timer.interval == 300
        assert b.service.get_confirmation_status()["sent"] is False and requests(b) == []
        asked_at = Clock.current.isoformat()
        Clock.advance(120)
        await connect(b)
        (request,) = requests(b)
        assert (request["value"], request["timestamp"]) == (12.401, asked_at)
        assert b.service.get_confirmation_status()["sent"] is True
        assert b.service._confirmation_timer is timer, "the time limit counts from the reading"

        await connect(b)
        assert len(requests(b)) == 1
        await b.answer("confirm")
        assert b.service.previous_value == 12.401 and b.service.current_state["status"] == "ok"

    run(tmp_path, monkeypatch, scenario)


def test_answers_are_subscribed_before_the_request_is_sent(tmp_path, monkeypatch):
    async def scenario(b):
        await wait_offline(b)
        b.client.reset_mock()
        await connect(b)
        calls = [(c[0], c[1][0]) for c in b.client.mock_calls if c[0] in ("subscribe", "publish")]
        assert calls.index(("subscribe", "watermeter/confirmation_response")) < calls.index(("publish", REQUEST))

    run(tmp_path, monkeypatch, scenario)


def test_nothing_is_sent_when_the_waiting_ended_during_the_outage(tmp_path, monkeypatch):
    async def scenario(b):
        for end in (b.time_out, b.service.reset_previous_value, lambda: b.service.set_manual_value(12.3)):
            await b.service.reset_previous_value()
            await connect(b)
            await wait_offline(b)
            assert b.service._pending_confirmation
            await end()
            assert b.service._pending_confirmation is None
            await connect(b)
            assert requests(b) == []

    run(tmp_path, monkeypatch, scenario)


def test_unanswered_reading_is_discarded_and_reading_goes_on(tmp_path, monkeypatch):
    async def scenario(b):
        await wait_offline(b)
        await b.time_out()
        assert b.service.previous_value == 12.3 and b.service.current_state["status"] == "timeout"
        await b.read(dials=("3.0", "0.1", "1.0", "0.0"))
        assert b.service.previous_value == 12.301 and b.service.current_state["status"] == "ok"

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("payload", ["correct:12,4", "correct:nan", "correct:inf", "correct:-1", "correct:1e6", "maybe"])
def test_answer_that_is_not_understood_does_not_stop_the_time_limit(tmp_path, monkeypatch, payload):
    async def scenario(b):
        await b.read()
        await b.read(**ODD)
        await b.answer(payload)
        assert b.service._pending_confirmation and b.service._confirmation_timer.is_alive()

    run(tmp_path, monkeypatch, scenario)


# ----- Restart -----


@pytest.mark.parametrize("connected", [True, False])
def test_restart_while_waiting_goes_back_to_the_last_confirmed_value(tmp_path, monkeypatch, connected):
    async def scenario(b):
        await b.read()
        await connect(b, connected)
        stored = (tmp_path / "state.json").read_bytes()
        confirmed = after_restart(tmp_path)
        await b.read(**ODD)
        assert b.service.previous_value == 12.401 and b.service._pending_confirmation
        assert (tmp_path / "state.json").read_bytes() == stored
        assert after_restart(tmp_path) == confirmed and confirmed[0] == 12.3

    run(tmp_path, monkeypatch, scenario)


def test_restart_while_the_first_value_ever_waits(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read(**ODD)
        assert b.service._pending_confirmation
        assert after_restart(tmp_path) == (None, None, [], None)
        await b.answer("confirm")
        assert after_restart(tmp_path)[0] == 12.401

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize(
    "end, value, history",  # the first reading is in the history twice
    [
        (lambda b: b.answer("confirm"), 12.401, [12.3, 12.3, 12.401]),
        (lambda b: b.answer("reject"), 12.3, [12.3, 12.3]),
        (lambda b: b.answer("correct:12.3040"), 12.304, [12.3, 12.3, 12.304]),
        (lambda b: b.time_out(), 12.3, [12.3, 12.3]),
        (lambda b: b.service.set_manual_value(12.35), 12.35, [12.35]),
        (lambda b: b.service.reset_previous_value(), None, []),
    ],
    ids=["confirm", "decline", "correct", "timeout", "manual value", "reset"],
)
@pytest.mark.parametrize("connected", [True, False])
def test_restart_after_the_waiting_ended(tmp_path, monkeypatch, end, value, history, connected):
    async def scenario(b):
        await b.read()
        await b.read(**ODD)
        b.client.is_connected.return_value = connected
        await end(b)
        assert b.service._pending_confirmation is None
        now = (b.service.previous_value, b.service.last_update_time, b.service.rate_history)
        assert after_restart(tmp_path)[:3] == now
        assert (now[0], [v for v, _ in now[2]]) == (value, history)

    run(tmp_path, monkeypatch, scenario)


def test_state_file_keeps_the_shape_that_older_versions_read(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read()
        await b.read(**ODD)
        assert set(json.loads((tmp_path / "state.json").read_text())) == {
            "previous_value",
            "last_update_time",
            "published_value",
            "rate_history",
        }

    run(tmp_path, monkeypatch, scenario)
