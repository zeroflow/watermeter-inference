"""Structured findings of a reading, next to the unchanged notes, MQTT payloads and API fields (design D6)."""

import asyncio
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.unit.reading_scenarios import bench, predictions, run_scenarios
from watermeter import health
from watermeter.findings import note, to_finding
from watermeter.position_utils import calculate_total

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "reading_outputs.json"


def recorded_outputs(tmp_path, monkeypatch):
    """Every byte sent over MQTT and every byte of the status, per reading; ``findings`` is the only new field."""
    result = {}

    def visit(scenario, step, b):
        b.service.refresh_health()
        state = {key: value for key, value in b.service.current_state.items() if key != "findings"}
        sent = [[call.args[0], call.args[1]] for call in b.client.publish.call_args_list]
        result[f"{scenario}: {step}"] = {
            "status": state["status"],
            "total_value": state["total_value"],
            "warnings": list(state["warnings"]),
            "published": len(sent),
            "sha256": hashlib.sha256(json.dumps([sent, json.dumps(state, sort_keys=True)]).encode()).hexdigest(),
        }

    run_scenarios(tmp_path, monkeypatch, visit)
    return result


def test_warnings_mqtt_payloads_and_status_fields_are_unchanged(tmp_path, monkeypatch):
    """The recording was made with the code before the findings existed (commit 8be184c). Do not record it again.

    The texts for the reasons of the alignment came later; without them the output is still the same.
    Eight entries were changed by hand for the published value: during a hold the raw sensor gets the accepted value,
    and a clearly lower first value after a reset carries last_reset.
    Eleven more and three new ones belong to the rules for the digits (whole_number.py): the hint of STUCK names the
    Config page instead of a reset; "jump" is refused because its last wheel can be turning, so the readings after it
    keep the accepted total; "digit corrected" needs no correction any more, because an unclear digit follows the dials.
    Fourteen new ones, all with "waits", belong to doubtful steps, which count with the third reading. The third reading
    comes when the single one came before, so its entry is unchanged. Except "after a manual value: high without history":
    it is no longer the first reading of the service, so its message has a processing_duration.
    A first value counts with the third reading too: 22 new entries with "waits", and the ten that follow them are no
    longer the first reading of the service either. "last digit can be turning" is new. "first after the reset" follows a waiting reading, not a rejected
    one, so it reports the pipeline status OK. "rolling digit" starts with a value entered by hand, because a turning
    wheel cannot give the first value; the average flow of its three readings starts there. The hashes no longer
    depend on the order of the keys in the status, which changed with the waiting readings; all of them were computed
    again with the code before that and differed only in the entries named here.
    Two entries changed with elapsed.py, "confirmation: declined" and "timed out", and only in
    last_valid_reading_age_seconds: it is the age of the value that counts again, not of the declined one.
    One entry is a new step, "corrected: dial corrected": the last value is no reason for a correction any more, so the
    step now shows a dial that contradicts the dial before it.
    """
    recorded = json.loads(GOLDEN.read_text())
    with patch.dict(health.ALIGNMENT_TEXTS, clear=True):
        outputs = recorded_outputs(tmp_path, monkeypatch)
    assert list(outputs) == list(recorded) and len(recorded) > 50
    for step, output in outputs.items():
        assert output == recorded[step], step


CONFIG = {"images": {"process_separate": False}, "detection": {"digits": {"count": 3}, "analogs": {"count": 4}}}


def findings_of(digits, dials, previous_value=None):
    total, raw = calculate_total(CONFIG, predictions(digits, dials), previous_value=previous_value, hours=5 / 60)
    assert [f["text"] for f in raw["findings"]] == raw["notes"]
    return total, [{k: v for k, v in f.items() if k != "text"} for f in raw["findings"]]


def test_mismatch_names_both_dials_and_the_expected_value():
    total, findings = findings_of(("0", "1", "2"), ("1.44", "8.25", "2.5", "5.0"))
    assert total == 12.1825
    assert findings == [
        {
            "kind": "dials_mismatch",
            "position": "analog_1",
            "value": "1.44",
            "neighbour": "analog_2",
            "neighbour_value": "8.25",
            "expected": 1.825,
        }
    ]


def test_expected_value_is_the_one_the_cascade_uses():
    """The finer dial has rolled over: its resolved value counts, not the 9.7 it shows."""
    _, findings = findings_of(("0", "1", "2"), ("5.5", "9.7", "0.3", "3.2"))
    assert [(f["position"], f["expected"]) for f in findings] == [("analog_1", 5.0032)]


@pytest.mark.parametrize(
    "digits, previous, expected",
    [
        (("0", "1", "2"), 12.99, ("digit_3", "2", "3", "012", "013")),
        (("0", "1", "NAN"), 12.99, ("digit_3", "NAN", "3", "01?", "013")),
        (("0", "1", "9"), 19.99, ("digit_3", "9", "0", "019", "020")),
    ],
)
def test_digit_taken_from_the_dials(digits, previous, expected):
    _, (finding,) = findings_of(digits, ("0.0", "0.5", "5.0", "0.0"), previous)
    assert finding["kind"] == "digits_from_dials"
    assert tuple(finding[k] for k in ("position", "value", "expected", "shown", "used")) == expected


@pytest.mark.parametrize(
    "digits, dials, previous, expected",
    [
        (("0", "NAN", "2"), ("3.0",) * 4, None, {"kind": "digit_unresolved", "position": "digit_2", "value": "NAN"}),
        (("0", "4", "NAN"), ("3.0",) * 4, 12.3, {"kind": "digit_contradicts", "position": "digit_3", "value": "NAN"}),
        (("0", None, "2"), ("3.0",) * 4, None, {"kind": "not_read", "position": "digit_2"}),
        (("0", "1", "ERROR"), ("3.0",) * 4, None, {"kind": "not_read", "position": "digit_3", "value": "ERROR"}),
        (
            ("0", "1", "2"),
            ("3.0", "NaN", "3.0", "3.0"),
            None,
            {"kind": "not_read", "position": "analog_2", "value": "NaN"},
        ),
        (("0", "1", "2"), ("3.0", "3.0", None, "3.0"), None, {"kind": "not_read", "position": "analog_3"}),
    ],
)
def test_unresolved_reading_names_the_position(digits, dials, previous, expected):
    total, findings = findings_of(digits, dials, previous)
    assert total is None and expected in findings


def test_findings_always_belong_to_the_stored_warnings(tmp_path, monkeypatch):
    """After every step, also after an answer over MQTT: each warning has its finding, and nothing else has a text."""
    seen = set()

    def visit(scenario, step, b):
        state = b.service.current_state
        json.dumps(state, allow_nan=False)  # /api/status refuses NaN
        seen.update(f["kind"] for f in state["findings"])
        if state["findings"] != [{"kind": "value_reset"}]:  # the reset keeps the old warnings
            assert [f["text"] for f in state["findings"] if "text" in f] == state["warnings"], (scenario, step)

    run_scenarios(tmp_path, monkeypatch, visit)
    assert {"declined", "corrected_by_user", "confirmation_timed_out", "manual_value", "rejected_in_a_row"} <= seen


def test_findings_stay_while_the_next_reading_runs(tmp_path, monkeypatch):
    async def scenario():
        with bench(tmp_path, monkeypatch) as b:
            await b.start(12.3)
            await b.read(dials=("3.5", "0.1", "1.0", "0.0"))
            during = {}

            async def fetch():
                during.update(copy.deepcopy(b.service.current_state))

            b.service.fetch_whole_image = fetch
            await b.service.process_reading()
            return during

    during = asyncio.run(scenario())
    assert during["processing"] and during["warnings"] == []
    assert [f["kind"] for f in during["findings"]] == ["dials_mismatch"]


def test_status_api_contains_the_findings(test_client, mock_service):
    mock_service.current_state["findings"] = [to_finding(note("text", "low_confidence", position="digit_1"))]
    answer = test_client.get("/api/status").json()
    assert answer["findings"] == [{"kind": "low_confidence", "position": "digit_1", "text": "text"}]


def test_note_is_the_plain_text_everywhere():
    warning = note("Ä → 1", "low_confidence", position="digit_1")
    assert warning == "Ä → 1" and json.dumps([warning]) == json.dumps(["Ä → 1"]) and "; ".join([warning]) == "Ä → 1"
    assert to_finding(copy.deepcopy(warning)) == to_finding(warning)
    assert to_finding("plain") == {"kind": "other", "text": "plain"}
