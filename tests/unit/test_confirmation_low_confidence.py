"""Uncertain positions ask for a confirmation by their number, not as warnings. Whole readings, invented values."""

import asyncio

import pytest

from tests.unit.reading_scenarios import bench

SURE = {"dials": ("3.0", "0.1", "1.0", "0.0")}
ODD = {"dials": ("3.6", "0.4", "4.0", "0.0")}  # the first dial does not match the second
ONE = {"confidence": {"analog_2": 0.4}}
TWO = {"confidence": {"analog_2": 0.4, "digit_3": 0.5}}


@pytest.mark.parametrize(
    "reading, confirmation, low_confidence, reason",
    [
        ({**SURE, **ONE}, {}, {}, None),
        ({**SURE, **TWO}, {}, {}, "2 position(s) below confidence threshold"),
        ({**SURE, **TWO}, {}, {"warn_enabled": False}, "2 position(s) below confidence threshold"),
        ({**SURE, **TWO}, {"min_low_confidence_positions": 3}, {}, None),
        ({**SURE, **ONE}, {"min_low_confidence_positions": 1}, {}, "1 position(s) below confidence threshold"),
        (ODD, {}, {}, "1 warning(s) on this reading"),
        ({**ODD, **ONE}, {}, {}, "1 warning(s) on this reading"),
        ({**ODD, **ONE}, {"min_warnings": 2}, {}, None),
    ],
)
def test_what_asks_for_a_confirmation(tmp_path, monkeypatch, reading, confirmation, low_confidence, reason):
    async def run():
        sections = {"confirmation": {"enabled": True, **confirmation}, "low_confidence": low_confidence}
        # Not the subject: a high flow asks too
        sections["confirmation"]["max_rate_jump_factor"] = 1e9
        with bench(tmp_path, monkeypatch, **sections) as b:
            await b.start(12.3)
            assert b.service._pending_confirmation is None
            await b.read(**reading)
            pending = b.service._pending_confirmation
            assert (pending and pending["reason"]) == reason
            marked = [f for f in b.service.current_state["findings"] if f["kind"] == "low_confidence"]
            expected = 0 if low_confidence.get("warn_enabled") is False else len(reading.get("confidence", {}))
            assert len(marked) == expected, "Home still names every uncertain position"

    asyncio.run(run())
