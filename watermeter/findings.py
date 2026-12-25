"""Facts behind a warning, so that the web UI does not have to parse its text.

A warning stays a plain string for MQTT, logs and the API. ``note`` attaches what the text says as data;
``to_finding`` reads it back. ``watermeter/reading_view.py`` has the sentence for every kind.
"""

from collections.abc import Iterable


class Note(str):
    """A warning text that carries its facts. Equal to, and serialized like, the plain text."""

    facts: dict


def note(text: str, kind: str, **facts) -> Note:
    """Warning ``text`` of the given kind. Usual facts: position, value, neighbour, neighbour_value, expected."""
    result = Note(text)
    result.facts = {"kind": kind, **facts}
    return result


def to_finding(warning: str) -> dict:
    """JSON-ready finding of a warning; kind ``other`` for a plain string."""
    return {**getattr(warning, "facts", {"kind": "other"}), "text": str(warning)}


def set_warnings(state: dict, warnings: list[str], extra: Iterable[dict] = ()) -> None:
    """The only way to store the warnings of a finished reading: the findings always belong to them.

    ``extra`` are findings without a warning, such as a value set by hand.
    """
    state["warnings"] = warnings
    state["findings"] = [*(to_finding(w) for w in warnings), *extra]
