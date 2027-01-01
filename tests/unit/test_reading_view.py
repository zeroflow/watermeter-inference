"""The view of Home: exactly one status, texts, marked position and the register (design D5)."""

import ast
import asyncio
import copy
import dataclasses
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.unit.reading_scenarios import Clock, bench, run_scenarios
from watermeter import reading_view, watermeter_service
from watermeter.findings import note, set_warnings
from watermeter.health import HealthLimits, HealthResult, HealthSnapshot, evaluate
from watermeter.meter_state import MeterState
from watermeter.reading_view import ACCEPTED, CHECK, FAULT, READING, SENTENCES, build_view, plain

ROOT = Path(__file__).resolve().parents[2]
CONFIG = {
    "images": {"process_separate": False},
    "detection": {"digits": {"count": 3}, "analogs": {"count": 4}},
    "inference": {"confidence_threshold": 0.8},
    "trigger": {"mode": "mqtt"},
    "homeassistant": {"device": {"name": "Garden meter"}},
}
GOOD = HealthResult(False, "ok", "The reading is current.", "", "2026-01-05T12:00:00+00:00", 60)
BAD = HealthResult(
    True, "pipeline_failed", "The camera did not deliver an image.", "Check it.", "2026-01-05T12:00:00+00:00", 7500
)
UNKNOWN_AGE = dataclasses.replace(GOOD, last_good_reading=None, age_seconds=None)

MISMATCH = note(
    "analog_1/analog_2 inconsistent (0.39)",
    "dials_mismatch",
    position="analog_1",
    value="1.44",
    neighbour="analog_2",
    neighbour_value="8.25",
    expected=1.825,
)
LOW = note("Low confidence: digit_2 = 1 (41.0%)", "low_confidence", position="digit_2", value="1", confidence=0.41)
LEAK = note("Sustained consumption", "possible_leak", rate=0.12, minutes=45, readings=3)
REVERSE = note("Reverse detected: 12.3000 → 12.2000", "below_previous", value=12.2, previous=12.3)
STEP_BACK = note("Small backward jitter ignored", "small_step_back", value=12.2995, previous=12.3)
STEP_WAITS = note("Step waits", "step_waits", value=12.4, previous=12.3, change=0.1, missing=2)
PENDING = {"value": 12.3, "reason": "2 position(s) below confidence threshold", "timeout_minutes": 5}


def make_state(warnings=(), extra=(), **values):
    state = MeterState(ha_publish_enabled=True).current_state
    state.update(status="ok", pipeline_status="OK")
    set_warnings(state, list(warnings), extra)
    state.update(values)
    return state


def rejected(value=12.2, reasons=(REVERSE,), warnings=None, **values):
    state = make_state(reasons if warnings is None else warnings, status="rejected", pipeline_status="REJECTED")
    state.update(last_rejected_value=value, total_value=value, last_rejected_reasons=list(reasons))
    state.update(values)
    return state


def view(state, value=12.3, health=GOOD, connected=True, config=CONFIG, **kwargs):
    before = copy.deepcopy(state)
    result = build_view(state, value, config, health, connected, **{"published_value": value, **kwargs})
    assert state == before, "the view must not change the state"
    return result


def words(status):
    return " ".join(
        [status.title, status.text, status.action, *(f"{i.title} {i.text} {i.action}" for i in status.more)]
        + list(status.details)
    )


# ----- One status for every state -----

TABLE = {
    # name: (arguments of view, state, title, position, text that must be there)
    "accepted": ({"state": make_state()}, ACCEPTED, "Accepted", None, "Nothing to do"),
    "accepted, publishing off": (
        {"state": make_state(ha_publish_enabled=False)},
        ACCEPTED,
        "Accepted",
        None,
        "Sending to Home Assistant is switched off",
    ),
    "health problem": (
        {"state": make_state(), "health": BAD},
        FAULT,
        "The camera did not deliver an image",
        None,
        "out of date",
    ),
    "health problem without a value": (
        {"state": make_state(), "health": BAD, "value": None},
        FAULT,
        "The camera did not deliver an image",
        None,
        "There is no accepted value",
    ),
    "health problem while reading": (
        {"state": make_state(processing=True, status="processing"), "health": BAD},
        FAULT,
        "The camera did not deliver an image",
        None,
        "out of date",
    ),
    "health problem while waiting": (
        {"state": make_state(status="pending_confirmation"), "health": BAD, "confirmation": PENDING},
        FAULT,
        "The camera did not deliver an image",
        None,
        "not confirmed",
    ),
    "reading": (
        {"state": make_state(processing=True, status="processing")},
        READING,
        "Reading now",
        None,
        "12.3000 m³ stays until the new reading is checked",
    ),
    "first reading": (
        {"state": make_state(processing=True, status="processing"), "value": None, "health": UNKNOWN_AGE},
        READING,
        "Reading now",
        None,
        "There is no value yet",
    ),
    "never read": (
        {"state": make_state(status="idle"), "value": None, "health": UNKNOWN_AGE},
        CHECK,
        "No value yet",
        None,
        "Read now",
    ),
    "restarted": (
        {"state": make_state(status="idle")},
        CHECK,
        "Not read since the start",
        None,
        "stored before the restart",
    ),
    "rejected": (
        {"state": rejected()},
        CHECK,
        "The camera reads 12.2000 m³, but 12.3000 m³ is stored",
        None,
        "The reading is below the stored value, and a meter does not run backwards. 12.3000 m³ still counts",
    ),
    "rejected, next one running": (
        {"state": rejected(processing=True, status="processing")},
        CHECK,
        "The camera reads 12.2000 m³, but 12.3000 m³ is stored",
        None,
        "12.3000 m³ still counts",
    ),
    "rejected without a first value": (
        {"state": rejected(), "value": None, "health": UNKNOWN_AGE},
        CHECK,
        "No meter value yet",
        None,
        "The first value counts when all digits are clear and three readings in a row agree",
    ),
    "waiting": (
        {"state": make_state([LOW], status="pending_confirmation"), "confirmation": PENDING, "published_value": 12.1},
        CHECK,
        "Waiting for your confirmation",
        None,
        "12.3000 m³ does not count yet. Reason: 2 position(s) below confidence threshold. Home Assistant still shows 12.1000",
    ),
    "confirmation not asked yet": (
        {
            "state": make_state([LOW], status="pending_confirmation"),
            "confirmation": {**PENDING, "sent": False},
            "connected": False,
        },
        CHECK,
        "Waiting for your confirmation",
        None,
        "The request goes to Home Assistant as soon as MQTT is connected",
    ),
    "small step back": (
        {"state": make_state([STEP_BACK], status="warning")},
        ACCEPTED,
        "Accepted",
        None,
        "A small step back was ignored. The camera read 12.2995, slightly less than 12.3000.",
    ),
    "manual value": (
        {"state": make_state(extra=[{"kind": "manual_value"}])},
        ACCEPTED,
        "Set by hand",
        None,
        "entered, not read",
    ),
    "reset": (
        {"state": make_state([MISMATCH], findings=[{"kind": "value_reset"}]), "value": None, "health": UNKNOWN_AGE},
        CHECK,
        "No value after the reset",
        None,
        "The first value counts when all digits are clear and three readings in a row agree",
    ),
    "age unknown": (
        {"state": make_state(), "health": UNKNOWN_AGE},
        CHECK,
        "The age of the value is unknown",
        None,
        "Check the clock",
    ),
    "disconnected": (
        {"state": make_state(), "connected": False},
        CHECK,
        "MQTT is not connected",
        None,
        "gets no new values",
    ),
    "Home Assistant higher": (
        {"state": make_state(), "published_value": 12.5},
        CHECK,
        "Home Assistant shows another value",
        None,
        "It keeps 12.5000 m³ until the next accepted reading. The accepted value is 12.3000 m³.",
    ),
    "Home Assistant slightly higher": (
        {"state": make_state(), "published_value": 12.45},
        CHECK,
        "Home Assistant shows another value",
        None,
        "It keeps 12.4500 m³ until the meter has reached it. The accepted value is 12.3000 m³.",
    ),
    "leak": (
        {"state": make_state([LEAK], leak_warning=True)},
        CHECK,
        "Water keeps running",
        None,
        "0.120 m³ per hour over 45 min",
    ),
    "degraded": (
        {"state": make_state(pipeline_status="DEGRADED", consecutive_alignment_failures=3)},
        CHECK,
        "The last camera images could not be used",
        None,
        "Failed in a row: 3",
    ),
    "dials do not match": (
        {"state": make_state([MISMATCH], status="warning")},
        CHECK,
        "Accepted, but A1 needs a look",
        "analog_1",
        "A1 reads 1.44. A2 is at 8.25, which puts A1 near 1.82.",
    ),
    "low confidence": (
        {"state": make_state([LOW], status="warning")},
        CHECK,
        "Accepted, but D2 is uncertain",
        "digit_2",
        "read as 1 with a confidence of only 41.0 %",
    ),
    "unknown warning": (
        {"state": make_state(["analog_2 smells odd"], status="warning")},
        CHECK,
        "Accepted, but something needs a look",
        None,
        "A2 smells odd",
    ),
    "models missing at the last reading": (
        {"state": make_state([note("No inference models", "no_models")], status="no_models")},
        CHECK,
        "No recognition models were loaded",
        None,
        "12.3000 m³ is the last accepted value",
    ),
    "step waits": (
        {"state": make_state([STEP_WAITS, LOW], status="waiting")},
        CHECK,
        "A step is being checked",
        None,
        "it counts only when 2 more readings in a row agree. 12.3000 m³ still counts. Nothing to do",
    ),
    "step waits while the next reading runs": (
        {"state": make_state([STEP_WAITS], processing=True, status="processing")},
        CHECK,
        "A step is being checked",
        None,
        "The camera read 12.4000 m³, 0.1000 more than the last value.",
    ),
    "unknown status": (
        {"state": make_state(status="new state")},
        CHECK,
        "The last reading did not finish",
        None,
        "State: new state",
    ),
}


@pytest.mark.parametrize("name", TABLE)
def test_state_gives_one_status(name):
    arguments, state, title, position, text = TABLE[name]
    result = view(**arguments)
    status = result.status
    assert (status.state, status.title, status.position) == (state, title, position)
    assert text in f"{status.text} {status.action}"
    assert [c.id for c in result.columns if c.marked] == ([position] if position else [])
    assert (status.reason is not None) == (state == FAULT)
    if state != ACCEPTED:
        assert not status.title == "Accepted"
    if state in (CHECK, FAULT):
        assert status.action, "a finding says what to do"


def test_every_other_status_of_the_service_is_never_accepted():
    """Read from the code, so that a new status cannot turn into "Accepted" unnoticed."""
    known = set()
    for file in ("watermeter_service.py", "confirmation.py", "meter_state.py"):
        for node in ast.walk(ast.parse((ROOT / "watermeter" / file).read_text())):
            if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]).endswith("current_state['status']"):
                known |= {
                    c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)
                }
    assert {"alignment_failed", "timeout", "no_models", "pending_confirmation", "error"} <= known
    for status in known - {"ok", "warning"}:
        assert view(make_state(status=status)).status.state != ACCEPTED, status


# ----- Order -----


def test_order_within_check():
    state = rejected(warnings=[REVERSE, MISMATCH, LOW, "something else", LEAK], leak_warning=True)
    status = view(state, connected=False, published_value=12.5).status
    titles = [status.title, *(item.title for item in status.more)]
    assert titles == [
        "The camera reads 12.2000 m³, but 12.3000 m³ is stored",
        "MQTT is not connected",
        "Home Assistant shows another value",
        "Water keeps running",
        "Something needs a look",
    ]
    assert [text.split(" was ")[0].split(" reads ")[0] for text in status.details] == ["A1", "D2"]
    assert status.position is None, "only the leading finding marks a position"


def test_disconnected_leads_before_a_position_and_both_are_readable():
    status = view(make_state([MISMATCH], status="warning"), connected=False).status
    assert status.title == "MQTT is not connected" and status.position is None
    assert "A1 reads 1.44" in words(status)


def test_fault_lists_the_other_findings():
    status = view(rejected(warnings=[REVERSE, MISMATCH]), health=BAD).status
    assert status.state == FAULT and status.action == "Check it."
    assert [i.title for i in status.more] == ["The camera reads 12.2000 m³, but 12.3000 m³ is stored"]
    assert "A1 reads 1.44" in status.details[0]
    assert status.button.label == "Correct the value" and not status.button.main, "the camera comes first"


def test_fault_does_not_repeat_its_own_message():
    health = dataclasses.replace(BAD, message="The reading failed with an unexpected error: boom.")
    assert view(make_state(["boom"], status="error"), health=health).status.more == ()


def test_check_stays_while_the_next_reading_runs():
    running = make_state([MISMATCH], processing=True, status="processing")
    running["warnings"] = []
    result = view(running)
    assert result.status == view(make_state([MISMATCH], status="warning")).status and result.reading


def test_note_without_action_neither_leads_nor_gets_lost():
    status = view(make_state([STEP_BACK, LOW], status="warning")).status
    assert status.title == "Accepted, but D2 is uncertain"
    assert [i.title for i in status.more] == ["A small step back was ignored"]
    running = make_state([STEP_BACK], processing=True, status="processing")
    running["warnings"] = []
    assert view(running).status.state == READING


def test_unsent_request_does_not_ask_for_an_answer():
    waiting = {"state": make_state(status="pending_confirmation"), "connected": False}
    unsent = view(**waiting, confirmation={**PENDING, "sent": False}).status
    assert "Confirm, correct or decline" not in words(unsent) and "within 5 min" in unsent.action
    assert "not affected" not in words(unsent), "the value waits for the connection"


def test_unresolved_reading_names_what_prevented_it():
    unclear = note("NAN digit inconsistent with previous value", "digit_contradicts", position="digit_3", value="NAN")
    status = view(rejected(None, [MISMATCH, unclear])).status
    assert status.position == "digit_3" and "D3 shows no clear digit" in status.text
    assert status.more == () and "A1 reads 1.44" in status.details[0]


@pytest.mark.parametrize(
    "mode, sends, texts",
    [
        ("mqtt", True, ["gets no new values", "do not start"]),
        ("cyclic", True, ["gets no new values"]),
        ("both", False, ["do not start"]),
        ("cyclic", False, None),
    ],
)
def test_connection_counts_only_if_something_depends_on_it(mode, sends, texts):
    config = {**CONFIG, "trigger": {"mode": mode}}
    status = view(make_state(ha_publish_enabled=sends), connected=False, config=config).status
    if texts is None:
        assert status.state == ACCEPTED
    else:
        assert [t for t in ("gets no new values", "do not start") if t in status.text] == texts


@pytest.mark.parametrize(
    "published, publishing, differs",
    [(12.30004, True, False), (12.3001, True, True), (13.0, False, False), (12.0, True, False)],
)
def test_other_value_in_home_assistant(published, publishing, differs):
    status = view(make_state(ha_publish_enabled=publishing), published_value=published).status
    assert (status.title == "Home Assistant shows another value") is differs


def test_key_changes_with_the_state_but_not_with_the_age():
    def key(state, **kwargs):
        return view(state, **kwargs).status.key

    older = dataclasses.replace(BAD, message="No reading was accepted for 46 min.", age_seconds=9999)
    assert key(make_state(), health=BAD) == key(make_state(), health=older)
    assert key(make_state()) == key(make_state(), health=dataclasses.replace(GOOD, age_seconds=90))
    keys = {key(make_state([w])) for w in (MISMATCH, LOW, LEAK, "a", "b")} | {key(make_state()), key(rejected())}
    assert len(keys) == 7


# ----- No warning gets lost -----


def kinds_in_the_code():
    """Kind of every note(...) call and of every finding written as a dict in the package."""
    kinds = set()
    for path in (ROOT / "watermeter").rglob("*.py"):
        if path.name in ("findings.py", "reading_view.py"):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "note":
                assert isinstance(node.args[1], ast.Constant), f"{path.name}:{node.lineno}: the kind must be a literal"
                kinds.add(node.args[1].value)
            elif isinstance(node, ast.Dict):
                keys = [getattr(key, "value", None) for key in node.keys]
                if "kind" in keys:
                    kinds.add(ast.literal_eval(node.values[keys.index("kind")]))
    return kinds


def test_every_kind_in_the_code_has_a_sentence_and_the_other_way_round():
    assert kinds_in_the_code() == set(SENTENCES)


def test_warnings_are_only_stored_together_with_their_findings():
    """A direct ``current_state["warnings"] = ...`` would leave old findings behind."""
    direct = []
    for path in (ROOT / "watermeter").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]).endswith("current_state['warnings']"):
                direct.append((path.name, ast.unparse(node.value)))
    assert direct == [("watermeter_service.py", "[]")], "only the start of a reading clears the warnings alone"


def test_every_warning_the_service_really_gives_is_shown(tmp_path, monkeypatch):
    """All warnings come from the real code. A new kind without a scenario fails here, and so does a lost warning."""
    shown = set()

    def visit(scenario, step, b):
        state = b.service.current_state
        result = b.service.reading_view()
        text = f"{words(result.status)} "
        assert "analog_" not in text and "digit_" not in text, (scenario, step)
        for finding in state["findings"]:
            kind = finding["kind"]
            shown.add(kind)
            if kind == "other":
                message = plain(finding["text"])
                assert message in text or message.rstrip(".") in result.status.title, (scenario, step, message)
                continue
            if kind == "rejected_in_a_row":
                assert text.count(f"The last {finding['count']} readings were rejected") == 1, (scenario, step)
                continue
            context = reading_view._Context({c.id: c.label for c in result.columns}, 4, result.unit, result.value_text)
            sentence = SENTENCES[kind](finding, context)  # raises if a fact is missing
            assert sentence.text in text, (scenario, step, kind)

    run_scenarios(tmp_path, monkeypatch, visit)
    without_reading = {"no_models", "first_value_by_hand", "start_model_doubt"}  # start models have their own tests
    assert shown - {"other"} == set(SENTENCES) - without_reading


def test_missing_models_are_shown(tmp_path, monkeypatch):
    async def scenario():
        with bench(tmp_path, monkeypatch) as b:
            await b.read()
            watermeter_service.get_inference_service.return_value.models_loaded = False
            await b.service.process_reading()
            during = b.service.reading_view().status
            watermeter_service.get_inference_service.return_value.models_loaded = True
            return during, b.service.reading_view().status

    during, later = asyncio.run(scenario())
    assert during.state == FAULT and "no recognition models are loaded" in during.title and during.more == ()
    assert later.state == CHECK and later.title == "No recognition models were loaded"


@pytest.mark.parametrize(
    "finding",
    [
        {"kind": "brand_new", "text": "digit_3 is upside down"},
        {"kind": "low_confidence", "text": "digit_3 is upside down"},
    ],
)
def test_unknown_or_incomplete_finding_shows_its_text(finding):
    state = make_state(status="warning", findings=[finding])
    assert view(state).status.text == "D3 is upside down"


def test_warning_without_any_finding_is_shown():
    state = make_state([MISMATCH], status="warning")
    state["warnings"] = [*state["warnings"], "added elsewhere"]
    assert "added elsewhere" in words(view(state).status)
    del state["findings"]
    assert "A1/A2 inconsistent" in words(view(state).status)


def test_plain_replaces_whole_position_ids_only():
    assert plain("digit_1, digit_12 and analog_3=1.0; mydigit_1") == "D1, D12 and A3=1.0; mydigit_1"
    assert plain("tens/ones", {"tens": "D1", "ones": "D2"}) == "D1/D2"


# ----- Real service: what the shown value is worth -----


def follow(tmp_path, monkeypatch, scenario, **sections):
    async def run():
        with bench(tmp_path, monkeypatch, **sections) as b:
            return await scenario(b)

    return asyncio.run(run())


def test_restart_shows_the_stored_value_as_not_read(tmp_path, monkeypatch):
    async def before(b):
        await b.start(12.3)

    async def after(b):
        stored = b.service.reading_view()
        await b.read(after=0)
        return stored, b.service.reading_view()

    with monkeypatch.context() as patches:
        follow(tmp_path, patches, before)
    stored, read = follow(tmp_path, monkeypatch, after)
    assert stored.value_text == "12.3000" and stored.status.title == "Not read since the start"
    assert [c.digit for c in stored.columns] == list("0123000")
    assert all(c.image is None and c.raw is None for c in stored.columns) and stored.evidence_note == ""
    assert read.status.state == ACCEPTED and read.columns[0].image


def test_value_is_never_accepted_after_the_camera_failed(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await b.read()
        views = []
        for kind in ("camera", "alignment", "recognition", "internal"):
            await b.fail(kind)
            views.append(b.service.reading_view())
        return views

    for result in follow(tmp_path, monkeypatch, scenario):
        assert result.status.state == FAULT and result.value_text == "12.3000"
        assert "can be out of date" in result.status.text and result.evidence_note


def test_rejected_reading_keeps_the_rollers_and_shows_the_new_evidence(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await b.read(digits=("0", "1", "5"), dials=("5.0", "0.0", "0.0", "0.0"))
        return b.service.reading_view(), b.service.current_state["total_value"]

    result, total = follow(tmp_path, monkeypatch, scenario)
    assert total == 15.5, "the API field keeps its meaning"
    assert "".join(c.digit for c in result.columns) == "0123000" and result.value_text == "12.3000"
    assert [c.raw for c in result.columns[:4]] == ["0", "1", "5", "5.0"]
    assert "15.5000" in result.status.title and "12.3000 m³ still counts" in result.status.text


def test_pending_value_is_flagged_and_goes_back_when_declined(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await b.read(dials=("3.6", "0.4", "4.0", "0.0"))
        waiting = b.service.reading_view()
        await b.answer("reject")
        return waiting, b.service.reading_view()

    waiting, declined = follow(tmp_path, monkeypatch, scenario, confirmation={"enabled": True})
    assert waiting.pending and waiting.value_text == "12.4040" and "does not count yet" in waiting.status.text
    assert not declined.pending and declined.value_text == "12.3000"
    assert "12.4040 was discarded" in declined.status.text and "12.3000 m³ still counts" in declined.status.text


def test_manual_value_and_reset_do_not_pretend_a_reading(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read(dials=("3.5", "0.1", "1.0", "0.0"))
        await b.service.set_manual_value(20.5)
        manual = b.service.reading_view()
        await b.service.reset_previous_value()
        return manual, b.service.reading_view()

    manual, reset = follow(tmp_path, monkeypatch, scenario)
    assert manual.value_text == "20.5000" and manual.status.title == "Set by hand"
    assert "before the value was changed" in manual.evidence_note
    assert reset.value_text is None and reset.label == "No value yet" and reset.accepted_at is None
    assert reset.status.title == "No value after the reset" and reset.status.more == ()
    assert all(c.digit is None for c in reset.columns)


def test_old_value_becomes_a_fault(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        Clock.advance(24 * 3600)
        return b.service.reading_view()

    result = follow(tmp_path, monkeypatch, scenario)
    assert result.status.state == FAULT and result.status.reason == "reading_too_old"
    assert result.age_seconds == 24 * 3600 and result.accepted_at == "2026-01-05T12:00:00+00:00"


def test_position_ids_do_not_appear_in_a_fault():
    now = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
    snapshot = HealthSnapshot("REJECTED", now, 0, 86400, consecutive_rejections=10, rejection_reason="digit_2: x")
    health = evaluate(snapshot, HealthLimits(3600, 10, True), now)
    assert "D2: x" in view(make_state(), health=health).status.title


# ----- Register -----


def register(digits, dials, value, state=None, **kwargs):
    config = {**CONFIG, "detection": {"digits": {"count": digits}, "analogs": {"count": dials}}}
    return view(state or make_state(), value=value, config=config, **kwargs)


@pytest.mark.parametrize("dials", range(7))
@pytest.mark.parametrize("digits", range(1, 7))
def test_columns_for_every_meter(digits, dials):
    value = float("123456"[:digits] + "." + ("654321"[:dials] or "0"))
    result = register(digits, dials, value)
    assert len(result.columns) == digits + dials
    assert "".join(c.digit for c in result.columns) == "123456"[:digits] + "654321"[:dials]
    assert [c.label for c in result.columns] == [f"D{i + 1}" for i in range(digits)] + [
        f"A{i + 1}" for i in range(dials)
    ]
    assert [c.id for c in result.columns] == [f"digit_{i + 1}" for i in range(digits)] + [
        f"analog_{i + 1}" for i in range(dials)
    ]
    assert [c.decimal for c in result.columns] == [False] * digits + [True] * dials
    assert [i for i, c in enumerate(result.columns) if c.unit] == [digits - 1]
    assert [float(c.place) for c in result.columns] == pytest.approx(
        [10.0 ** (digits - 1 - i) for i in range(digits + dials)]
    )
    assert result.value_text == f"{value:.{dials}f}" and result.label == f"{result.value_text} m³"


def test_places_are_written_out():
    assert [c.place for c in register(3, 4, 1.0).columns] == ["100", "10", "1", "0.1", "0.01", "0.001", "0.0001"]


@pytest.mark.parametrize("value, leading", [(0.0, 2), (0.5, 2), (7.0, 2), (12.3, 1), (100.0, 0), (105.0, 0)])
def test_leading_zeros(value, leading):
    assert [c.leading for c in register(3, 4, value).columns] == [True] * leading + [False] * (7 - leading)


def test_reading_of_zero_is_a_value():
    result = register(3, 4, 0.0)
    assert "".join(c.digit for c in result.columns) == "0000000" and result.value_text == "0.0000"
    assert result.status.state == ACCEPTED


def test_value_with_more_digits_than_the_meter_is_not_cut():
    result = register(3, 1, 1234.5)
    assert "".join(c.digit for c in result.columns) == "12345"
    assert [c.id for c in result.columns] == [None, "digit_1", "digit_2", "digit_3", "analog_1"]
    assert result.columns[0].place == "1000" and result.value_text == "1234.5"


def test_dials_only_and_nothing_configured():
    assert "".join(c.digit for c in register(0, 2, 0.6).columns) == "60"
    assert register(0, 0, None, health=UNKNOWN_AGE).columns == ()
    broken = {**CONFIG, "images": {"process_separate": True}}
    assert view(make_state(), config=broken, health=BAD).status.state == FAULT


def test_separate_images_use_their_own_ids():
    config = {**CONFIG, "images": {"process_separate": True, "digits": ["tens", "ones"], "arrows": ["dial"]}}
    state = make_state([note("x", "low_confidence", position="ones", value="2", confidence=0.4)], status="warning")
    result = view(state, config=config)
    assert result.status.title == "Accepted, but D2 is uncertain" and result.columns[1].marked
    assert [c.label for c in result.columns] == ["D1", "D2", "A1"]


def test_evidence():
    predictions = [
        {"id": "digit_3", "model": "digits", "class": "2", "confidence": 0.4, "image_base64": "ZDM="}
        | {"corrected_from": "1", "corrected_confidence": 0.5},
        {"id": "analog_1", "model": "arrows", "class": "3.04", "confidence": 0.8, "image_base64": "YTE="},
        {"id": "analog_2", "model": "arrows", "class": "0.4", "confidence": 0.79, "image_base64": "YTI="},
    ]
    columns = {c.label: c for c in view(make_state(predictions=predictions)).columns}
    assert (columns["D3"].raw, columns["D3"].digit, columns["D3"].low_confidence) == ("1", "2", "50.0 %")
    assert (columns["A1"].raw, columns["A1"].image, columns["A1"].helper_image) == ("3.04", "YTE=", "YTI=")
    assert columns["A1"].low_confidence is None and columns["A2"].low_confidence == "79.0 %"
    assert columns["D1"].image is None and columns["A2"].helper_image is None and columns["A1"].model == "arrows"


def test_heading_has_the_name_and_the_time():
    result = view(make_state())
    assert (result.name, result.accepted_at, result.age_seconds) == ("Garden meter", GOOD.last_good_reading, 60)
    assert view(make_state(), config={**CONFIG, "homeassistant": {}}).name == "Water meter"


# ----- The value is entered on Home -----


def test_no_value_with_a_start_model_asks_for_it_once():
    """The first look after the setup: one sentence, one button, and the positions only in the details."""
    by_hand = note("by hand", "first_value_by_hand", value=171.234)
    old = dataclasses.replace(BAD, reason="reading_too_old", message="No reading was accepted for 36 min.")
    for health, state in ((UNKNOWN_AGE, CHECK), (dataclasses.replace(old, last_good_reading=None), FAULT)):
        shown = rejected(171.234, [by_hand], [by_hand, MISMATCH, LOW])
        result = view(shown, value=None, health=health, start_models=("digits",))
        status = result.status
        assert (status.state, status.title, status.more) == (state, "No meter value yet", ())
        assert (status.button.label, status.button.main) == ("Enter the value", True)
        assert words(status).count("nter the value") == 1 and "Config page" not in words(status)
        assert "A1 reads 1.44" in words(status) and "Compare the image" not in words(status)
        assert "images are dark" in " ".join(status.details)
        assert (result.suggested, result.suggested_from) == ("171.2340", "reading")
    assert "36 min" in status.details[0]


def test_a_rejection_is_reported_once():
    row = note("STUCK", "rejected_in_a_row", count=206)
    health = dataclasses.replace(
        BAD, reason="rejected_repeatedly", message="The last 206 readings were rejected: Reverse detected: 12.3 → 12.2."
    )
    status = view(rejected(warnings=[REVERSE, MISMATCH, row]), health=health).status
    assert status.state == FAULT and status.more == () and status.button == reading_view.Button("Correct the value")
    assert words(status).count("rejected") == 1 and "Reverse detected" not in words(status)
    again = view(rejected(warnings=[REVERSE, note("STUCK", "rejected_in_a_row", count=207)]), health=health).status
    assert again.key == status.key, "a further one of the same kind is not announced"


def test_a_misread_digit_is_not_answered_with_another_value():
    doubt = note("Not certain", "start_model_doubt", value=171.234, previous=68.234, change=103.0, most=0.5)
    status = view(rejected(171.234, [doubt]), value=68.234).status
    assert not status.button.main and "If 68.2340 is right, keep it" in status.action and "misreads it" in status.action


@pytest.mark.parametrize(
    "state, value, expected",
    [
        (rejected(), 12.3, ("12.2000", "reading")),
        (rejected(processing=True, status="processing"), 12.3, ("12.2000", "reading")),
        (rejected(status="error", pipeline_status="FAILED"), 12.3, ("12.2000", "reading")),
        (rejected(status="waiting", total_value=12.4), 12.3, ("12.3000", "value")),
        (rejected(None), 12.3, ("12.3000", "value")),
        (make_state(total_value=12.3), 12.3, ("12.3000", "value")),
        (make_state(status="idle"), None, ("", "")),
        (rejected(0.0), 12.3, ("0.0000", "reading")),
    ],
)
def test_what_the_field_starts_with(state, value, expected):
    result = view(state, value=value)
    assert (result.suggested, result.suggested_from) == expected


@pytest.mark.parametrize("name", TABLE)
def test_the_value_can_be_entered_whenever_it_is_missing_or_was_rejected(name):
    arguments = TABLE[name][0]
    button = view(**arguments).status.button
    if arguments.get("value", 12.3) is None or arguments["state"]["status"] == "rejected":
        assert button and not button.href
    assert button is None or button.label


def test_an_unfinished_setup_comes_before_the_value():
    def button(reason, message):
        health = dataclasses.replace(BAD, reason=reason, message=message, last_good_reading=None)
        return view(make_state(status="idle"), value=None, health=health).status.button

    assert button("setup_incomplete", "Setup is not finished: no camera address is set.").href == "/roi-config?setup=1"
    assert button("setup_incomplete", "Setup is not finished: no recognition models are loaded.").href == "/training"
    lost = button("value_lost", "The stored meter value could not be read and is lost.")
    assert lost.main and not lost.href


def test_the_same_advice_is_given_once():
    status = view(make_state([MISMATCH, LOW], status="warning")).status
    assert "Compare the image" in status.action and status.more[0].action == "" and status.more[0].text


def test_view_module_is_pure():
    """No clock, no files, no services: everything comes in as an argument."""
    source = (ROOT / "watermeter" / "reading_view.py").read_text()
    imported = {n.module for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Import) for a in n.names}
    assert imported == {"re", "collections.abc", "dataclasses", "health", "position_utils", "published_value"}
    # That module has a clock too, for a new meter cycle; the view takes only its two pure functions
    assert "import excess, is_held\n" in source


# ----- Boxes that may not fit -----


def with_regions(*names, **images):
    region = {"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1}
    detection = {
        **CONFIG["detection"],
        "markers": [region, region],
        "digits": {**CONFIG["detection"]["digits"], "rois": [region]},
        "analogs": {**CONFIG["detection"]["analogs"], "rois": [region]},
        "regions_to_check": list(names),
    }
    return {**CONFIG, "detection": detection, "images": images}


@pytest.mark.parametrize(
    ("names", "listed"),
    [
        (["digits"], "Check the digits:"),
        (["markers", "analogs"], "Check the markers and dials:"),
        (["markers", "digits", "analogs"], "Check the markers, digits and dials:"),
    ],
)
def test_regions_to_check_are_a_note_and_nothing_else(names, listed):
    for state in (make_state(), rejected()):
        before = view(state)
        after = view(state, config=with_regions(*names))
        assert listed in after.regions.text
        assert dataclasses.replace(after, regions=None) == before


@pytest.mark.parametrize("names", [[], ["houses"], [["digits"]]])
def test_no_note_without_regions_to_check(names):
    assert view(make_state(), config=with_regions(*names)).regions is None
    assert view(make_state(), config={**CONFIG, "detection": {"regions_to_check": ["digits"]}}).regions is None
    assert view(make_state(), config=with_regions("digits", process_separate=True)).regions is None
