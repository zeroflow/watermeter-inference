"""Builds everything Home shows about the reading: the register, its evidence and the one status.

Pure: no clock, no file, no global state. The template prints the result without deciding anything, so the rule for
the one status can be tested without a browser. A value is only called accepted when nothing speaks against it.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from .health import MISREAD, HealthResult
from .position_utils import DialDoubts, get_position_ids, regions_to_check
from .published_value import excess, is_held

FAULT, CHECK, READING, ACCEPTED = "fault", "check", "reading", "accepted"

_GOOD_STATUS = ("ok", "warning")
_COMPARE = "Compare the image with the meter. If the value is wrong, correct it on the Config page."
_COMPARE_VALUE = "Compare the value with the meter. If it is wrong, correct it on the Config page."
_CORRECT = "If the value is wrong, correct it on the Config page."


@dataclass(frozen=True)
class Column:
    """One roller with its evidence. ``id`` is None for a roller that no camera position belongs to."""

    id: str | None
    label: str
    model: str
    place: str  # place value: "100", "1", "0.01"
    digit: str | None  # None without a value
    decimal: bool
    leading: bool  # a leading zero
    unit: bool  # the ones: the decimal point follows
    image: str | None = None  # base64
    helper_image: str | None = None  # the next smaller dial, for labelling
    raw: str | None = None  # as recognized, before any correction
    low_confidence: str | None = None  # "41.0 %", only below the threshold
    marked: bool = False


@dataclass(frozen=True)
class Button:
    """The way out beside the title. Without ``href`` it opens the dialog that enters the value."""

    label: str
    main: bool = True  # solves what the title says; otherwise it is only one of several ways
    href: str = ""


@dataclass(frozen=True)
class Item:
    """One finding in words."""

    title: str
    text: str = ""
    action: str = ""
    position: str | None = None
    doubt: bool = False  # doubts the value, although it was accepted
    button: Button | None = None
    key: str = ""  # stands for the text in the key of the status, if the text changes with every reading
    refused: bool = False  # the reading does not count: this explains a health problem better than its message


@dataclass(frozen=True)
class Status:
    """The one status. ``more`` holds the findings below the leading one."""

    state: str  # fault, check, reading or accepted
    key: str  # changes only when the status does: announce it then
    title: str
    text: str
    action: str
    position: str | None
    reason: str | None  # reason code of the health result, for a fault
    more: tuple[Item, ...] = ()
    button: Button | None = None
    details: tuple[str, ...] = ()  # about the last reading, folded: they do not lead to the value


@dataclass(frozen=True)
class ReadingView:
    """Everything the template needs."""

    name: str
    columns: tuple[Column, ...]
    value_text: str | None  # "12.3000", without the unit
    unit: str
    label: str  # the register as one text for screen readers
    accepted_at: str | None  # ISO time with zone
    age_seconds: int | None
    pending: bool  # the value shown still waits for a confirmation
    reading: bool  # a reading runs right now
    evidence_note: str
    status: Status
    start_models: str = ""  # what a start model reads, in words; a note and not a finding
    dials: Item | None = None  # the dials are not calibrated or show no needle; a note as well
    regions: Item | None = None  # the boxes may not fit since the correction of the image was changed
    suggested: str = ""  # what the field for the value starts with
    suggested_from: str = ""  # "reading": the last one, which was rejected; "value": the current value


@dataclass(frozen=True)
class _Context:
    """What the sentences need to know."""

    labels: dict[str, str]
    decimals: int
    unit: str
    value: str | None
    by_hand: bool = False  # a start model reads the digits: readings cannot give the first value

    @property
    def first_rule(self) -> str:
        return _BY_HAND_RULE if self.by_hand else _FIRST_RULE

    def label(self, position: str) -> str:
        return self.labels.get(position) or plain(position, self.labels)

    def number(self, value: float) -> str:
        return f"{value:.{self.decimals}f}"

    def amount(self, value: float) -> str:
        return f"{self.number(value)} {self.unit}"


def plain(text: str, labels: dict[str, str] | None = None) -> str:
    """Replace internal position ids in a text: ``analog_1`` becomes A1, ``digit_3`` becomes D3."""
    for position, label in sorted((labels or {}).items(), key=lambda item: -len(item[0])):
        text = re.sub(rf"(?<!\w){re.escape(position)}(?!\w)", label, text)
    return re.sub(r"(?<!\w)(digit|analog)_(\d+)(?!\w)", lambda m: ("D" if m[1] == "digit" else "A") + m[2], text)


# ----- Sentences: one per kind of finding, called with the finding and the context -----


def _dials_mismatch(f: dict, c: _Context) -> Item:
    position, neighbour = c.label(f["position"]), c.label(f["neighbour"])
    expected = f"{round(f['expected'], 2) % 10:.2f}"
    return Item(
        f"{position} needs a look",
        f"{position} reads {f['value']}. {neighbour} is at {f['neighbour_value']}, "
        f"which puts {position} near {expected}.",
        _COMPARE,
        f["position"],
    )


def _half_mismatch(f: dict, c: _Context) -> Item:
    position, neighbour = c.label(f["position"]), c.label(f["neighbour"])
    return Item(
        f"{position} needs a look",
        f"{position} reads {f['value']} and {neighbour} reads {f['neighbour_value']}. These do not fit together.",
        _COMPARE,
        f["position"],
    )


def _digits_from_dials(f: dict, c: _Context) -> Item:
    position = c.label(f["position"])
    if f["value"] == "NAN":
        text = f"{position} is between two digits. The last value and the dials put it at {f['expected']}."
    else:
        text = f"{position} reads {f['value']}, but the last value and the dials put it at {f['expected']}."
    return Item(
        f"{position} needs a look",
        f"{text} The digits were read as {f['shown']} and counted as {f['used']}.",
        _COMPARE,
        f["position"],
    )


def _digit_unresolved(f: dict, c: _Context) -> Item:
    position = c.label(f["position"])
    return Item(
        f"{position} is between two digits",
        f"{position} shows no clear digit, and there is no earlier value or dial to tell which one counts.",
        "Read again when the digit has moved on, or enter the value on the Config page.",
        f["position"],
    )


_ENDS_ALONE = "Readings count again when the digit is clear."
# True for two possible values: right after an entered one, only one of them is in reach
_ENTER_NOW = "To end this now, enter the value of the meter on the Config page."


def _digit_ambiguous(f: dict, c: _Context) -> Item:
    position = c.label(f["position"])
    low, high = f["possible"]
    return Item(
        f"{position} is not certain",
        f"{position} can be between two digits. Since the last accepted value, {c.number(low)} and {c.number(high)} "
        f"are both possible. {_ENDS_ALONE}",
        _ENTER_NOW,
        f["position"],
    )


def _digit_contradicts(f: dict, c: _Context) -> Item:
    position = c.label(f["position"])
    unclear = f"{position} shows no clear digit or is just turning, and the"
    if f["value"] != "NAN":
        unclear = f"{position} was read as {f['value']}. That is not certain, or the digit is just turning. The"
    return Item(
        f"{position} is not certain",
        f"{unclear} digits do not fit the last value. If it is turning, readings count again when the digit "
        "is clear.",
        MISREAD,  # and not _ENTER_NOW: the next reading would be refused in the same way
        f["position"],
    )


def _not_read(f: dict, c: _Context) -> Item:
    position, value = c.label(f["position"]), f.get("value")
    if value is None:
        text = f"There is no result for {position}."
    elif value == "ERROR":
        text = f"The recognition of {position} failed."
    else:
        text = f"{position} shows nothing that can be read ({value})."
    return Item(f"{position} was not read", text, "Check the image and the region on the ROI page.", f["position"])


def _low_confidence(f: dict, c: _Context) -> Item:
    position = c.label(f["position"])
    return Item(
        f"{position} is uncertain",
        f"{position} was read as {f['value']} with a confidence of only {f['confidence'] * 100:.1f} %.",
        _COMPARE,
        f["position"],
    )


def _corrected(f: dict, c: _Context) -> Item:
    position = c.label(f["position"])
    return Item(
        f"{position} was corrected",
        f"{position} was read as {f['value']}, which does not fit the dial before it. {f['expected']} was used.",
        _COMPARE,
        f["position"],
    )


def _small_step_back(f: dict, c: _Context) -> Item:
    return Item(
        "A small step back was ignored",
        f"The camera read {c.number(f['value'])}, slightly less than {c.number(f['previous'])}. "
        "The higher value stays, because small steps back come from reading the dials.",
    )


def _baseline_moved(f: dict, c: _Context) -> Item:
    return Item(
        "The value was moved",
        f"{f['readings']} readings in a row agreed with each other but not with {c.number(f['previous'])}. "
        f"{c.amount(f['value'])} counts now.",
        f"Compare it with the meter. {_CORRECT}",
    )


def _below_previous(f: dict, c: _Context) -> Item:
    return Item("The reading is too low", "The reading is below the stored value, and a meter does not run backwards.")


def _jump_too_high(f: dict, c: _Context) -> Item:
    return Item(
        "The reading is too high",
        f"The reading is {c.amount(f['change'])} above the stored value. One step may be {f['limit']:g} {c.unit}.",
    )


def _start_model_doubt(f: dict, c: _Context) -> Item:
    change = f["change"]
    text = f"The reading is {c.amount(abs(change))} {'below' if change < 0 else 'above'} the stored value"
    if abs(change) < f["most"]:
        text += ", but the readings before it were much too low, so a digit is probably misread."
    else:
        text += ". A start model reads the digits and may have misread one, so readings cannot move the value that far."
    return Item("The reading is not certain", text)


# The rule for a value that nothing can be compared with, and the way around it
_FIRST_RULE = "The first value counts when all digits are clear and three readings in a row agree."
_BY_HAND_RULE = (
    "The first value has to be entered by hand, because a start model reads the digits and often misreads them."
)
_ENTER_FIRST = "Enter the value of the meter. That ends the wait at once."
_ENTER = Button("Enter the value")
_ENTER_OR_WAIT = Button("Enter the value", main=False)
_CORRECT_VALUE = Button("Correct the value")
_CORRECT_OR_NOT = Button("Correct the value", main=False)


def _first_value_unclear(f: dict, c: _Context) -> Item:
    position = c.label(f["position"])
    if f["turning"]:
        text = f"{position} can be turning right now, so it is not certain which digit counts."
    else:
        text = f"{position} shows no clear digit."
    return Item(f"{position} is not certain", text, _ENTER_FIRST, f["position"])


def _first_value_by_hand(f: dict, c: _Context) -> Item:
    return Item("No meter value yet", "", _ENTER_FIRST, button=_ENTER)  # the rule stands beside every rejected first value


def _step_waits(f: dict, c: _Context) -> Item:
    missing = f"{f['missing']} more reading{'' if f['missing'] == 1 else 's'} in a row"
    if f["previous"] is None:
        return Item(
            "The first value is being checked",
            f"The camera read {c.amount(f['value'])}. There is no earlier value to compare it with, so it counts only "
            f"when {missing} agree{'s' if f['missing'] == 1 else ''}.",
            f"The next readings decide. If you do not want to wait: {_ENTER_FIRST[0].lower()}{_ENTER_FIRST[1:]}",
            button=_ENTER_OR_WAIT,
        )
    return Item(
        "A step is being checked",
        f"The camera read {c.amount(f['value'])}, {c.number(f['change'])} more than the last value. A step like this "
        f"can come from a misread dial, so it counts only when {missing} agree{'s' if f['missing'] == 1 else ''}. "
        f"{c.amount(f['previous'])} still counts.",
        f"Nothing to do: the next readings decide. If {c.number(f['value'])} is right and should count now, "
        "set it on the Config page.",
    )


def _flow_too_high(f: dict, c: _Context) -> Item:
    return Item(
        "The reading is too high",
        f"The step means {f['rate']:.2f} {c.unit} per hour. The limit is {f['limit']:g}.",
    )


def _flow_high(f: dict, c: _Context) -> Item:
    return Item(
        "High consumption",
        f"The step to {c.amount(f['value'])} means {f['rate']:.2f} {c.unit} per hour. "
        f"The limit is {f['limit']:g}. The value counts.",
        f"Compare it with the meter. {_CORRECT}",
    )


def _possible_leak(f: dict, c: _Context) -> Item:
    return Item(
        "Water keeps running",
        f"{f['readings']} intervals in a row show consumption: {f['rate']:.3f} {c.unit} per hour "
        f"over {f['minutes']} min. This can be a leak. The value counts.",
        "If nobody uses water, check taps, toilets and pipes.",
    )


def _rejected_in_a_row(f: dict, c: _Context) -> Item:
    return Item(
        f"{f['count']} readings in a row were rejected",
        (
            "Later readings are compared with the same value and can be rejected too."
            if c.value
            else "None of them could be the first value."
        ),
        _COMPARE_VALUE if c.value else _ENTER_FIRST,
    )


def _no_models(f: dict, c: _Context) -> Item:
    return Item(
        "No recognition models were loaded",
        "The last reading could not start without them."
        + (f" {c.value} {c.unit} is the last accepted value." if c.value else ""),
        "Train or import models on the Training page, then select Read now.",
    )


def _discarded(f: dict, c: _Context, reason: str) -> Item:
    named = f"{c.number(f['value'])} was" if f.get("value") is not None else "The reading was"
    kept = f"{c.value} {c.unit} still counts." if c.value else "There is no earlier value."
    return Item(
        "Reading rejected",
        f"{named} discarded, because {reason}. {kept}",
        "If the value is wrong, correct it." if c.value else _ENTER_FIRST,
        button=_CORRECT_OR_NOT if c.value else _ENTER,
    )


def _declined(f: dict, c: _Context) -> Item:
    return _discarded(f, c, "it was declined in Home Assistant")


def _confirmation_timed_out(f: dict, c: _Context) -> Item:
    return _discarded(f, c, "nobody confirmed it in time")


def _manual_value(f: dict, c: _Context) -> Item:
    return Item("Set by hand", "This value was entered, not read. The next reading is compared with it.")


def _corrected_by_user(f: dict, c: _Context) -> Item:
    return Item(
        "Corrected by hand",
        f"{c.number(f['previous'])} was changed to {c.amount(f['value'])} in Home Assistant. "
        "The next reading is compared with it.",
    )


def _value_reset(f: dict, c: _Context) -> Item:
    return Item(
        "No value after the reset",
        f"The stored value was deleted. {c.first_rule}",
        _ENTER_FIRST if c.by_hand else f"{_ENTER_FIRST} Or select Read now until three readings agree.",
        button=_ENTER,
    )


SENTENCES: dict[str, Callable[[dict, _Context], Item]] = {
    "dials_mismatch": _dials_mismatch,
    "half_mismatch": _half_mismatch,
    "digits_from_dials": _digits_from_dials,
    "digit_unresolved": _digit_unresolved,
    "digit_ambiguous": _digit_ambiguous,
    "digit_contradicts": _digit_contradicts,
    "not_read": _not_read,
    "low_confidence": _low_confidence,
    "corrected": _corrected,
    "small_step_back": _small_step_back,
    "baseline_moved": _baseline_moved,
    "below_previous": _below_previous,
    "jump_too_high": _jump_too_high,
    "start_model_doubt": _start_model_doubt,
    "step_waits": _step_waits,
    "first_value_unclear": _first_value_unclear,
    "first_value_by_hand": _first_value_by_hand,
    "flow_too_high": _flow_too_high,
    "flow_high": _flow_high,
    "possible_leak": _possible_leak,
    "rejected_in_a_row": _rejected_in_a_row,
    "no_models": _no_models,
    "declined": _declined,
    "confirmation_timed_out": _confirmation_timed_out,
    "manual_value": _manual_value,
    "corrected_by_user": _corrected_by_user,
    "value_reset": _value_reset,
}

# Order of the findings within "check"; every kind that is missing here comes last
_FIRST = ("declined", "confirmation_timed_out", "no_models", "step_waits")
_LEAK = ("possible_leak",)
_POSITIONS = ("dials_mismatch", "half_mismatch", "digits_from_dials", "corrected", "digit_unresolved")
_POSITIONS += ("digit_ambiguous", "digit_contradicts", "first_value_unclear", "not_read")
_LOW_CONFIDENCE = ("low_confidence",)
_PREVENTS = (
    "first_value_by_hand",
    "digit_unresolved",
    "digit_ambiguous",
    "digit_contradicts",
    "first_value_unclear",
    "not_read",
)
_PREVENTS += ("start_model_doubt", "below_previous", "jump_too_high", "flow_too_high")
_NO_FIRST_VALUE = ("first_value_by_hand", "step_waits", "first_value_unclear", "digit_unresolved", "not_read")
# The user decided about the value: this does not need a look
_BY_HAND = ("manual_value", "corrected_by_user")
# Worth knowing, but nothing to do: a note does not need a look either
_NOTES = ("small_step_back",)


def _sentence(finding: dict, context: _Context) -> Item:
    """Words for a finding. An unknown kind shows the text of its warning, so nothing is lost."""
    text = plain(str(finding.get("text") or finding.get("kind") or "Unknown finding"), context.labels)
    sentence = SENTENCES.get(finding.get("kind", ""))
    if sentence is not None:
        try:
            return sentence(finding, context)
        except (KeyError, TypeError, ValueError):  # facts are missing
            pass
    return Item("Something needs a look", text, _COMPARE_VALUE, doubt=True)


def _findings(state: dict, health: HealthResult) -> list[dict]:
    """Stored findings plus every warning that none of them covers, except what the health message already says."""
    findings = list(state.get("findings") or [])
    if any(f.get("kind") == "value_reset" for f in findings):
        return findings  # the warnings belong to the value that is gone
    covered = {f.get("text") for f in findings}
    findings += [{"kind": "other", "text": str(w)} for w in state.get("warnings") or [] if str(w) not in covered]
    if not health.problem:
        return findings
    models_named = health.reason == "model_refused" or "no recognition models are loaded" in health.message
    return [
        f
        for f in findings
        if not (f.get("kind") == "other" and f.get("text") and f["text"].strip().rstrip(".") in health.message)
        and not (f.get("kind") == "no_models" and models_named)
    ]


def _of_kind(findings: list[dict], kinds: tuple[str, ...], context: _Context) -> list[Item]:
    return [_sentence(f, context) for kind in kinds for f in findings if f.get("kind") == kind]


def _is_rejected(state: dict) -> bool:
    """Whether the last reading was rejected, also while the next one runs."""
    return state.get("status") == "rejected" or (
        bool(state.get("processing")) and state.get("pipeline_status") == "REJECTED"
    )


def _rejected(
    state: dict, findings: list[dict], health: HealthResult, context: _Context
) -> tuple[Item, list[dict], list[str]]:
    """The rejected reading in words, the findings that are not part of it, and its details."""
    reasons = [str(reason) for reason in state.get("last_rejected_reasons") or []]
    causes = [f for f in findings if f.get("text") in reasons]
    causes += [{"kind": "other", "text": r} for r in reasons if r not in {f.get("text") for f in causes}]
    # An unresolved reading lists all its notes as reasons: name what prevented it, the rest stays a finding
    causes = [f for f in causes if f.get("kind") in _PREVENTS] or causes
    kinds = {f.get("kind") for f in causes}
    items = [_sentence(f, context) for f in causes]
    because = [i.text for i in items if i.text]
    rest = [f for f in findings if f not in causes and f.get("kind") != "rejected_in_a_row"]
    count = next((f.get("count") for f in findings if f.get("kind") == "rejected_in_a_row"), None)
    rejected = f"The last {count} readings were rejected." if count else "The last reading was rejected."
    value = state.get("last_rejected_value")
    read = "The images gave no complete reading." if value is None else f"The camera read {context.amount(value)}."
    details: list[str] = []
    button: Button | None

    if not context.value:
        title, action, button = "No meter value yet", _ENTER_FIRST, _ENTER
        text = [context.first_rule, read, *because]
        details = [rejected, "If the images are dark or show something else, check the camera and the regions."]
        if health.reason == "reading_too_old":
            details.insert(0, health.message)
    else:
        kept = f"{context.value} {context.unit} still counts."
        text = [rejected, *because, kept]
        if health.reason == "reading_too_old":
            text.insert(0, health.message)
        if value is None:
            title = "The last images gave no complete reading"
            button = _CORRECT_OR_NOT
            action = "Compare the images with the meter. "
            if "digit_ambiguous" in kinds:
                action, button = action + _ENTER_NOW, _CORRECT_VALUE
            elif "digit_contradicts" in kinds:
                action += f"If {context.value} is wrong, enter the right one. {MISREAD}"
            else:
                action += "If the value is wrong, correct it."
        else:
            title = f"The camera reads {context.amount(value)}, but {context.amount(float(context.value))} is stored"
            if "start_model_doubt" in kinds:  # more often a misread digit than a wrong value
                action, button = f"If {context.value} is right, keep it. {MISREAD}", _CORRECT_OR_NOT
            else:
                action = f"If {context.number(value)} is right, correct the value. {MISREAD}"
                button = _CORRECT_VALUE
    position = next((i.position for i in items if i.position), None)
    key = " ".join(sorted(str(kind) for kind in kinds))
    return Item(title, " ".join(text), action, position, button=button, key=f"rejected {key}", refused=True), rest, details


def _pending(state: dict, confirmation: dict, published_value: float | None, context: _Context) -> Item:
    reason = plain(str(confirmation.get("reason") or "it needs a look"), context.labels)
    if state.get("ha_publish_enabled") and published_value is not None:
        sent = f"Home Assistant still shows {context.amount(published_value)}."
    else:
        sent = "It was not sent to Home Assistant."
    minutes = confirmation.get("timeout_minutes", 5)
    if confirmation.get("sent", True):
        action = f"Confirm, correct or decline it in Home Assistant within {minutes} min. After that it is discarded."
    else:
        action = (
            "The request goes to Home Assistant as soon as MQTT is connected. "
            f"Without an answer within {minutes} min of the reading the value is discarded."
        )
    return Item(
        "Waiting for your confirmation",
        f"{context.value} {context.unit} does not count yet. Reason: {reason}. {sent}",
        action,
    )


def _connection(state: dict, config: dict, confirmation: dict | None, problem: str | None) -> Item | None:
    """The missing MQTT connection, if anything depends on it."""
    sends = bool(state.get("ha_publish_enabled"))
    triggers = (config.get("trigger") or {}).get("mode", "mqtt") in ("mqtt", "both")
    if not sends and not triggers:
        return None
    parts = [problem] if problem else []
    if not confirmation:
        parts.append("The value shown here is not affected.")
    if sends:
        parts.append("Home Assistant gets no new values until the connection is back.")
    if triggers:
        parts.append("Readings that are triggered over MQTT do not start.")
    return Item(
        "MQTT is not connected",
        " ".join(parts),
        "Check the broker and the MQTT settings on the ROI page.",
        button=Button("Open the ROI page", href="/roi-config"),
    )


def _published_differs(
    state: dict, value: float | None, published: float | None, config: dict, context: _Context
) -> Item | None:
    """Home Assistant shows more than Home: a small excess is held, a larger one ends with the next accepted value."""
    if value is None or published is None or not state.get("ha_publish_enabled"):
        return None
    if excess(published, value) <= 0:
        return None
    ends = "until the meter has reached it" if is_held(published, value, config) else "until the next accepted reading"
    return Item(
        "Home Assistant shows another value",
        f"It keeps {context.amount(published)} {ends}. The accepted value is {context.value} {context.unit}.",
        f"To send {context.value} now, set it as the value on the Config page.",
    )


def _checks(
    state: dict,
    value: float | None,
    findings: list[dict],
    health: HealthResult,
    mqtt: Item | None,
    published_value: float | None,
    confirmation: dict | None,
    config: dict,
    context: _Context,
) -> tuple[list[Item], list[str]]:
    """Everything that needs a look, the most important first, and the details of a reading that does not count."""
    status, reading = state.get("status"), bool(state.get("processing"))
    details: list[str] = []
    was_reset = any(f.get("kind") == "value_reset" for f in findings)
    items: list[Item] = []

    items += _of_kind(findings, _FIRST, context)
    rejected = _is_rejected(state)
    if rejected and not was_reset and not any(f.get("kind") == "declined" for f in findings):
        item, findings, details = _rejected(state, findings, health, context)
        items.append(item)

    if value is None:
        if was_reset and not reading:
            items += _of_kind(findings, ("value_reset",), context)
        elif not (reading or items or health.problem):
            if context.by_hand:
                text = f"The meter was not read so far. {_BY_HAND_RULE}"
                items.append(Item("No value yet", text, _ENTER_FIRST, button=_ENTER))
            else:
                text, action = "The meter was not read so far.", "Select Read now to read it."
                items.append(Item("No value yet", text, action, button=_ENTER_OR_WAIT))
    elif confirmation:
        items.append(_pending(state, confirmation, published_value, context))
    elif status == "idle" and not reading:
        items.append(
            Item(
                "Not read since the start",
                f"{context.value} {context.unit} is the value stored before the restart.",
                "Select Read now to read the meter.",
            )
        )
    elif not (reading or items or health.problem) and status not in _GOOD_STATUS:
        items.append(
            Item(
                "The last reading did not finish",
                f"{context.value} {context.unit} is the last accepted value. State: {status}.",
                "Select Read now to read the meter.",
            )
        )
    if value is not None and health.last_good_reading is None:
        items.append(
            Item(
                "The age of the value is unknown",
                "The time it was accepted is missing or in the future.",
                "Check the clock of the server, then select Read now.",
            )
        )
    if mqtt:
        items.append(mqtt)
    if not confirmation:
        differs = _published_differs(state, value, published_value, config, context)
        items += [differs] if differs else []

    items += _of_kind(findings, _LEAK, context)
    if state.get("leak_warning") and not any(f.get("kind") in _LEAK for f in findings):
        items.append(Item("Water keeps running", "This can be a leak.", "Check taps, toilets and pipes."))
    if state.get("pipeline_status") == "DEGRADED":
        items.append(
            Item(
                "The last camera images could not be used",
                f"Failed in a row: {state.get('consecutive_alignment_failures', 0)}. The value counts, but gets older.",
                "Check that the camera has not moved, the lens is clean and the light works.",
            )
        )
    positions = _of_kind(findings, _POSITIONS + _LOW_CONFIDENCE, context)
    if value is None or rejected:  # what to do is said above, and the same for all of them
        details += [f"{i.text}{'' if i.action == _COMPARE else ' ' + i.action}" for i in positions]
    else:
        items += positions
    placed = (*_FIRST, *_LEAK, *_POSITIONS, *_LOW_CONFIDENCE, *_BY_HAND, *_NOTES, "value_reset")
    items += [_sentence(f, context) for f in findings if f.get("kind") not in placed]
    if items:  # alone they stand under "Accepted"
        items += _of_kind(findings, _NOTES, context)
    return items, details


def _key(state: str, *parts: str | None) -> str:
    return ":".join([state, *(part or "" for part in parts)])


def _links(health: HealthResult) -> Button | None:
    """Where a health problem is solved, if that is another page."""
    if health.reason == "dials_contradict":
        return Button("Open the Calibration page", href="/calibration")
    if health.reason == "camera_address_refused":
        return Button("Change the camera address", href="/roi-config?setup=1")
    if health.reason == "model_refused" or "no recognition models" in health.message:
        return Button("Open Training", href="/training")
    if health.reason == "setup_incomplete":
        return Button("Finish the setup", href="/roi-config?setup=1")
    return None


def _fault(
    state: dict,
    value: float | None,
    findings: list[dict],
    checks: list[Item],
    details: list[str],
    health: HealthResult,
    confirmation: dict | None,
    context: _Context,
) -> Status:
    refusing = health.reason in ("rejected_repeatedly", "reading_too_old")
    if refusing and checks and checks[0].refused:  # says the same as the health message, and what to do
        lead, more = checks[0], checks[1:]
        key = _key(FAULT, health.reason, lead.key)
        return Status(
            FAULT, key, lead.title, lead.text, lead.action, lead.position, health.reason, tuple(more), lead.button,
            tuple(details),
        )

    if value is None:
        counts = "There is no accepted value."
    elif confirmation:
        counts = "The value shown is not confirmed."
    elif health.reason == "value_not_stored":
        counts = "The value shown is the last accepted one and counts until a restart."
    elif health.reason == "dials_contradict":
        counts = "Readings are still accepted."
    else:
        counts = "The value shown is the last accepted one and can be out of date."
    hint, button = health.hint, _links(health)
    if value is None and button is None:
        if refusing and any(f.get("kind") in _NO_FIRST_VALUE for f in findings):
            hint = _ENTER_FIRST  # readings arrive, but none of them can be the first value
        button = _ENTER if hint == _ENTER_FIRST or health.reason == "value_lost" else _ENTER_OR_WAIT
    elif button is None and _is_rejected(state):
        button = _CORRECT_OR_NOT
    if button == _ENTER:  # the same advice once
        details = [*(i.text for i in checks if i.refused), *details]
        checks = [i for i in checks if not i.refused]
    message = plain(health.message, context.labels).rstrip(".")
    return Status(
        FAULT, _key(FAULT, health.reason), message, counts, hint, None, health.reason, tuple(checks), button,
        tuple(details),
    )


def _status(
    state: dict,
    value: float | None,
    findings: list[dict],
    checks: list[Item],
    details: list[str],
    health: HealthResult,
    confirmation: dict | None,
    context: _Context,
) -> Status:
    """The first of fault, check, reading and accepted that applies."""
    reading = bool(state.get("processing"))
    if health.problem:
        return _fault(state, value, findings, checks, details, health, confirmation, context)

    if checks:
        lead = checks[0]
        title = lead.title
        settled = state.get("status") in _GOOD_STATUS or (reading and state.get("pipeline_status") == "OK")
        if value is not None and settled and (lead.position or lead.doubt):
            title = f"Accepted, but {title.replace('Something', 'something')}"
        key = _key(CHECK, lead.key or title, lead.position, "" if lead.key else lead.text)
        button = lead.button
        if value is None and button is None:
            button = _ENTER_OR_WAIT
        return Status(
            CHECK, key, title, lead.text, lead.action, lead.position, None, tuple(checks[1:]), button, tuple(details)
        )

    if reading:
        stays = (
            f"{context.value} {context.unit} stays until the new reading is checked."
            if value is not None
            else "There is no value yet."
        )
        button = _ENTER_OR_WAIT if value is None else None
        return Status(READING, _key(READING), "Reading now", stays, "", None, None, button=button)

    by_hand = _of_kind(findings, _BY_HAND, context)
    if by_hand:
        title, text = by_hand[0].title, by_hand[0].text
    else:
        notes = [f"{i.title}. {i.text}" for i in _of_kind(findings, _NOTES, context)]
        title, text = "Accepted", " ".join(notes) or "Nothing to do."
    if not state.get("ha_publish_enabled"):
        text += " Sending to Home Assistant is switched off."
    return Status(ACCEPTED, _key(ACCEPTED, title), title, text, "", None, None)


def _once(status: Status) -> Status:
    """The same advice is given once, and the way over the Config page only if there is no shorter one."""
    here = status.button is not None and not status.button.href

    def text(action: str) -> str:
        return action.replace(" on the Config page", "") if here else action

    said, more = {status.action}, []
    for item in status.more:
        more.append(replace(item, action="" if item.action in said else text(item.action)))
        said.add(item.action)
    return replace(status, action=text(status.action), more=tuple(more))


def _suggestion(state: dict, context: _Context) -> tuple[str, str]:
    """What the field for the value starts with: the last complete reading if it was rejected, or the current value."""
    read = state.get("last_rejected_value")
    if read is not None and state.get("total_value") == read:  # another total is from a later reading
        return context.number(read), "reading"
    return (context.value, "value") if context.value else ("", "")


_ONLY_FOR_IMAGES = "Start models often misread and are only meant for collecting images."
_START_MODELS = {
    ("digits",): f"The digits are read by a start model. {_ONLY_FOR_IMAGES}",
    ("arrows",): f"The dials are read by a start model. {_ONLY_FOR_IMAGES}",
    ("digits", "arrows"): f"The digits and dials are read by start models. {_ONLY_FOR_IMAGES}",
}


def _names(positions: tuple[str, ...], labels: dict[str, str]) -> str:
    names = [plain(p, labels) for p in positions]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _misfit(doubts: DialDoubts, labels: dict[str, str], dials: list[str], unit: str) -> Item | None:
    """A calibration that does not fit any more, or never did where the needle is now."""
    misfit = [(position, by) for position, by in doubts.misfit if position in dials[:-1]]
    if not misfit:
        return None
    parts = []
    for position, by in misfit:
        neighbour = plain(dials[dials.index(position) + 1], labels)
        direction = "lower" if by < 0 else "higher"
        parts.append(f"{plain(position, labels)} is read {abs(by):.2f} {direction} than {neighbour} demands.")
    step = f"{10.0 ** -(1 + min(dials.index(position) for position, _ in misfit)):g}"
    text = f"{' '.join(parts)} A difference of 0.5 makes the value wrong by {step} {unit}."
    title = f"The calibration of {_names(tuple(position for position, _ in misfit), labels)} does not fit."
    if doubts.progress == "collecting":
        return Item(title, f"{text} Images for a new calibration are being collected.", "See the progress")
    if doubts.progress == "running":
        return Item(title, f"{text} The calibration is running.", "See the progress")
    if doubts.progress == "failed":
        return Item(title, f"{text} The last calibration failed.", "See why and try again")
    return Item(title, text, "Calibrate the dials again")


def _outdated(doubts: DialDoubts, unit: str) -> Item:
    """The dials have a calibration, but it was made for another picture of the camera."""
    title, step, action = {
        "question": ("Was the camera moved?", "The new reference image differs from the earlier one.", "Answer"),
        "moved": ("The camera was moved.", "The dials have to be calibrated again.", "Calibrate the dials again"),
        "shifted": ("The reference image has shifted.", "The dials have to be calibrated again.", "Calibrate the dials again"),
        "settings": (
            "Rotation, lens or tilt were changed.",
            "The dials have to be calibrated again.",
            "Calibrate the dials again",
        ),
    }.get(doubts.outdated, ("The calibration is not used.", "The reference image is being checked.", "See the calibration"))
    text = f"{step} Until then the value can be wrong by 0.1 {unit} or more, and dials can seem to contradict each other."
    if doubts.outdated == "question":
        text = (
            f"{step} Until you answer and calibrate again, the dials are read without the calibration. The value can be "
            f"wrong by 0.1 {unit} or more, and dials can seem to contradict each other."
        )
        return Item(title, text, action)
    if doubts.progress == "collecting":
        return Item(title, f"{text} Images for the calibration are being collected.", "See the progress")
    if doubts.progress == "running":
        return Item(title, f"{text} The calibration is running.", "See the progress")
    return Item(title, text, action)


def _dials(doubts: DialDoubts, labels: dict[str, str], dials: list[str], unit: str) -> Item | None:
    """What to do so that the dials are read exactly. ``action`` is the text of the link to the Calibration page."""
    if doubts.no_needle:
        return Item(
            "Needles not found.",
            f"Hardly anything in the image of {_names(doubts.no_needle, labels)} has the colour of the needles, which "
            "is red unless you changed it. The values of the dials can be completely wrong.",
        )
    if doubts.outdated:
        return _outdated(doubts, unit)
    if not doubts.uncalibrated:
        return _misfit(doubts, labels, dials, unit)
    if set(doubts.uncalibrated) == set(dials):
        title = "Dials not calibrated yet."
    else:
        title = f"Not calibrated: {_names(doubts.uncalibrated, labels)}."
    text = f"Until then the value can be wrong by 0.1 {unit} or more, and dials can seem to contradict each other."
    if doubts.progress == "collecting":
        return Item(title, f"{text} Images for the calibration are being collected.", "See the progress")
    if doubts.progress == "running":
        return Item(title, f"{text} The calibration is running.", "See the progress")
    if doubts.progress == "failed":
        return Item(title, f"{text} The last calibration failed.", "See why and try again")
    return Item(title, f"{text} It takes about a day of normal water use and runs by itself.", "Calibrate the dials")


def _unchecked_regions(config: dict) -> Item | None:
    """The boxes kept their numbers when the correction of the image was changed, and nobody has checked them since."""
    names = {"markers": "markers", "digits": "digits", "analogs": "dials"}
    unchecked = [names[name] for name in regions_to_check(config)]
    if not unchecked or (config.get("images") or {}).get("process_separate", False):
        return None
    listed = " and ".join(filter(None, [", ".join(unchecked[:-1]), unchecked[-1]]))
    text = f"Rotation, lens or tilt were changed. Check the {listed}: readings can be wrong or fail until they fit."
    return Item("The boxes may not fit the image.", text, "Check the boxes")


def _positions(config: dict) -> tuple[list[str], list[str]]:
    try:
        digits, dials = get_position_ids(config)
    except KeyError:  # incomplete config: the health result says so, and Home must be able to show it
        return [], []
    return list(digits or []), list(dials or [])


def _columns(
    value: float | None,
    digit_ids: list[str],
    dial_ids: list[str],
    predictions: list[dict],
    threshold: float,
    marked: str | None,
) -> tuple[Column, ...]:
    by_id = {p["id"]: p for p in predictions}
    whole, decimals = None, None
    if value is not None:
        whole, _, decimals = f"{value:.{len(dial_ids)}f}".partition(".")
        whole = whole.zfill(len(digit_ids))
        if not digit_ids and whole == "0":
            whole = ""
    extra = len(whole) - len(digit_ids) if whole else 0  # a value with more digits than the meter is not cut

    def column(position: str | None, label: str, model: str, exponent: int, digit: str | None, **flags) -> Column:
        place = f"1{'0' * exponent}" if exponent >= 0 else f"0.{'0' * (-exponent - 1)}1"
        prediction = by_id.get(position) if position else None
        evidence = {}
        if prediction:
            confidence = prediction.get("corrected_confidence", prediction["confidence"])
            evidence = {
                "image": prediction.get("image_base64") or None,
                "raw": str(prediction.get("corrected_from", prediction["class"])),
                "low_confidence": f"{confidence * 100:.1f} %" if confidence < threshold else None,
            }
        return Column(
            position,
            label,
            model,
            place,
            digit,
            decimal=exponent < 0,
            unit=exponent == 0,
            marked=position is not None and position == marked,
            **{"leading": False, **evidence, **flags},
        )

    columns = []
    count = len(digit_ids) + extra
    for i in range(count):
        exponent = count - 1 - i
        leading = bool(whole) and exponent > 0 and not whole[: i + 1].strip("0")
        own = i - extra
        position = digit_ids[own] if own >= 0 else None
        label = f"D{own + 1}" if own >= 0 else ""
        columns.append(column(position, label, "digits", exponent, whole[i] if whole else None, leading=leading))
    for i, position in enumerate(dial_ids):
        following = by_id.get(dial_ids[i + 1]) if i + 1 < len(dial_ids) else None
        helper = (following or {}).get("image_base64") or None
        digit = decimals[i] if decimals else None
        columns.append(column(position, f"A{i + 1}", "arrows", -i - 1, digit, helper_image=helper))
    return tuple(columns)


def _evidence_note(state: dict, findings: list[dict], health: HealthResult) -> str:
    if not state.get("predictions"):
        return ""
    kinds = {f.get("kind") for f in findings}
    if kinds & {"value_reset", "manual_value"}:
        return "The images are from the reading before the value was changed."
    if health.reason in ("pipeline_failed", "pipeline_stale", "camera_address_refused"):
        return "The images are not from a finished reading or are older."
    return ""


def build_view(
    state: dict,
    accepted_value: float | None,
    config: dict,
    health: HealthResult,
    mqtt_connected: bool,
    published_value: float | None = None,
    confirmation: dict | None = None,
    start_models: tuple[str, ...] = (),
    mqtt_problem: str | None = None,
    dial_doubts: DialDoubts = DialDoubts(),
) -> ReadingView:
    """The view of Home.

    Args:
        state: ``current_state`` of the service.
        accepted_value: The baseline (``previous_value``). While ``confirmation`` is set it is the unconfirmed value.
        config: The running config.
        health: A fresh health result.
        mqtt_connected: Whether the broker is connected.
        published_value: The value Home Assistant has or gets with the next connection.
        confirmation: Details of the pending confirmation (``get_confirmation_status``), or None.
        start_models: What is read by a start model (``active_start_models``).
        mqtt_problem: Why the broker is not connected, if that is known.
        dial_doubts: What speaks against the dials in the calibrated mode.
    """
    digit_ids, dial_ids = _positions(config)
    labels = {position: f"D{i + 1}" for i, position in enumerate(digit_ids)}
    labels |= {position: f"A{i + 1}" for i, position in enumerate(dial_ids)}
    unit = state.get("unit") or "m³"
    value_text = None if accepted_value is None else f"{accepted_value:.{len(dial_ids)}f}"
    by_hand = "digits" in start_models and bool(digit_ids)
    context = _Context(labels, len(dial_ids), unit, value_text, by_hand)

    findings = _findings(state, health)
    mqtt = None if mqtt_connected else _connection(state, config, confirmation, mqtt_problem)
    checks, details = _checks(
        state, accepted_value, findings, health, mqtt, published_value, confirmation, config, context
    )
    status = _once(_status(state, accepted_value, findings, checks, details, health, confirmation, context))
    suggested, suggested_from = _suggestion(state, context)

    if health.reason == "dials_contradict":  # the status says it
        dial_doubts = dial_doubts._replace(misfit=())
    threshold = (config.get("inference") or {}).get("confidence_threshold", 0)
    predictions = state.get("predictions") or []
    device = (config.get("homeassistant") or {}).get("device") or {}
    return ReadingView(
        name=str(device.get("name") or "Water meter"),
        columns=_columns(accepted_value, digit_ids, dial_ids, predictions, threshold, status.position),
        value_text=value_text,
        unit=unit,
        label=f"{value_text} {unit}" if value_text else "No value yet",
        accepted_at=health.last_good_reading,
        age_seconds=health.age_seconds,
        pending=confirmation is not None,
        reading=bool(state.get("processing")),
        evidence_note=_evidence_note(state, findings, health),
        status=status,
        start_models=_START_MODELS.get(start_models, ""),
        dials=_dials(dial_doubts, labels, dial_ids, unit),
        regions=_unchecked_regions(config),
        suggested=suggested,
        suggested_from=suggested_from,
    )
