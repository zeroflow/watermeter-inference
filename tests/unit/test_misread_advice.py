"""What Home advises when readings are refused because of a digit. All meter values are invented."""

import pytest

from tests.unit.reading_scenarios import dials
from tests.unit.test_published_value import read, run, usage
from tests.unit.test_reading_after_gap import DAYS

ENDS = "To end this now"
WAY_OUT = ("labelling", "train", "activate")


def advice(b):
    status = b.service.reading_view().status
    return " ".join([status.title, status.text, status.action, *(f"{i.text} {i.action}" for i in status.more)])


def names_the_recognition(text):
    return "the recognition misreads it:" in text and all(word in text for word in WAY_OUT)


@pytest.mark.parametrize("shown, confidence", [("082", {}), ("582", {"digit_2": 0.5})])
def test_clear_digit_that_is_misread_after_the_value_was_entered(tmp_path, monkeypatch, shown, confidence):
    """The meter shows 032 and its last digit can be turning. The named digit need not be the one that is misread."""

    async def scenario(b):
        for _ in range(3):
            await b.start(32.95)
            await b.read(digits=tuple(shown), dials=dials(32.95), confidence=confidence)
            text = advice(b)
            assert b.service.current_state["findings"][0]["kind"] == "digit_contradicts"
            assert names_the_recognition(text) and ENDS not in text
            assert "read as" in text and "32.9500" in text
            assert "If 32.9500 is wrong" in text, "entering a value helps only then"
        for _ in range(10):
            await b.read(digits=tuple(shown), dials=dials(32.95), confidence=confidence)
        status = b.service.reading_view().status
        assert status.state == "fault" and names_the_recognition(status.action) and ENDS not in advice(b)

    run(tmp_path, monkeypatch, scenario)


def test_digit_that_is_really_turning(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await b.read(digits=("0", "4", "NAN"), dials=dials(12.95))
        assert "just turning" in advice(b) and "count again when the digit is clear" in advice(b)

    run(tmp_path, monkeypatch, scenario)


def test_two_possible_values_end_with_the_entered_one(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        turning = {"digits": ("0", "1", "NAN"), "dials": dials(13.95)}
        await b.read(**turning, after=5 * DAYS)
        assert ENDS in advice(b)
        await b.start(13.95)
        await b.read(**turning)
        assert usage(b) == 13.95 and b.service.current_state["status"] != "rejected"

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("misread", [88.333, 13.333])
def test_misread_value_beside_the_entered_one(tmp_path, monkeypatch, misread):
    async def scenario(b):
        await b.start(33.333)
        await read(b, misread)
        assert f"If {misread:.4f} is right, correct the value" in advice(b) and names_the_recognition(advice(b))

    run(tmp_path, monkeypatch, scenario)


def test_unreadable_position_is_no_question_of_the_training(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await b.read(digits=("0", "ERROR", "2"))
        assert not names_the_recognition(advice(b))

    run(tmp_path, monkeypatch, scenario)
