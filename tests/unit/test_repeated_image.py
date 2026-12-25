"""A camera that sends the same image again: it is a problem after the age limit, and it confirms nothing.

Whole readings on a real service. All meter values are invented.
"""

import json
from datetime import timedelta

import pytest

from tests.unit.reading_scenarios import Clock, dials, digits
from tests.unit.test_published_value import CONFIRM, read, run, usage
from tests.unit.test_reading_after_gap import DIGITS_ONLY, HOURS, status_text
from watermeter.image_pipeline import BrokenImage

MINUTE = 60
FAST_CYCLE = {"trigger": {"mode": "cyclic", "cyclic_interval": 300}}


def health(b):
    """The result, after a check that Home and Home Assistant get the same."""
    b.service._mqtt._availability_topic = "availability"  # as after the connect
    b.service.update_health()
    result = b.service.refresh_health()
    topic = b.service.config["homeassistant"]["publish_topic"] + "/health"
    sent = [json.loads(call.args[1]) for call in b.client.publish.call_args_list if call.args[0] == topic]
    assert (sent[-1]["problem"], sent[-1]["reason"]) == (result.problem, result.reason)
    assert (b.service.reading_view().status.state == "fault") == result.problem
    return result


def state(b):
    return b.service.current_state


async def pictures(b, value, count, repeats=5, after=MINUTE):
    """``count`` new pictures of the same value; each is read ``repeats`` times."""
    for _ in range(count):
        await read(b, value, after=after)
        await read(b, value, times=repeats - 1, after=after, same=True)


# ----- The problem -----


@pytest.mark.parametrize("separate", [False, True])
def test_camera_that_stopped_is_a_problem_until_a_new_image(tmp_path, monkeypatch, separate):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        await read(b, 12.3, times=6, same=True)
        assert not health(b).problem  # exactly 30 minutes
        await read(b, 12.3, same=True)
        result = health(b)
        assert result.reason == "image_repeated" and "camera" in result.message and "35 min" in result.message
        assert "health.max_reading_age_minutes" in result.hint
        assert "35 min" in status_text(b) and not state(b)["is_live"]
        assert state(b)["status"] == "ok" and result.age_seconds == 0  # the readings themselves go on
        await read(b, 12.3, times=20, same=True)
        assert "2 h 15 min" in health(b).message
        await read(b, 12.3)
        assert not health(b).problem and state(b)["is_live"]

    run(tmp_path, monkeypatch, scenario, images={"process_separate": separate}, **FAST_CYCLE)


def test_one_of_the_separate_images_changes(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        name = b.service.config["images"]["digits"][0]
        for number in range(12):
            Clock.advance(300)
            b.camera_works(same=True)
            b.service.fetch_images.return_value[name] = (b"new %d" % number, "digits")
            await b.service.process_reading()
            assert health(b).reason != "image_repeated"

    run(tmp_path, monkeypatch, scenario, images={"process_separate": True}, **FAST_CYCLE)


def test_missing_separate_image_is_no_new_image(tmp_path, monkeypatch):
    """It is a failed fetch, so it does not hide that the others are old."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        name = b.service.config["images"]["arrows"][-1]
        for number in range(7):
            await read(b, 12.3, same=True, after=150)
            Clock.advance(150)
            b.camera_works(same=True)
            del b.service.fetch_images.return_value[name]
            await b.service.process_reading()
        await read(b, 12.3, same=True)
        assert health(b).reason == "image_repeated"

    run(tmp_path, monkeypatch, scenario, images={"process_separate": True}, **FAST_CYCLE)


@pytest.mark.parametrize("interval", [MINUTE, 5 * MINUTE, 12 * HOURS])
def test_never_while_the_images_change(tmp_path, monkeypatch, interval):
    async def scenario(b):
        await b.start(12.3)
        for _ in range(100):
            await read(b, 12.3, after=interval)
            assert not health(b).problem

    run(tmp_path, monkeypatch, scenario, trigger={"mode": "cyclic", "cyclic_interval": interval})


def test_slow_camera_is_no_problem(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        for _ in range(30):
            await pictures(b, 12.3, 1)
            assert not health(b).problem

    run(tmp_path, monkeypatch, scenario, trigger={"mode": "cyclic", "cyclic_interval": MINUTE})


def test_failed_fetch_changes_nothing(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        await read(b, 12.3, times=3, same=True)
        for _ in range(3):
            await b.fail("camera")
            assert health(b).reason == "pipeline_failed"
        await read(b, 12.3, same=True)
        assert "35 min" in health(b).message
        await b.fail("camera")
        assert health(b).reason == "pipeline_failed"

    run(tmp_path, monkeypatch, scenario, **FAST_CYCLE)


def test_broken_answer_is_no_new_image(tmp_path, monkeypatch):
    """An error page between two copies of the old image does not hide that the camera has stopped."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        for _ in range(4):
            Clock.advance(300)
            b.camera_works(same=True)
            b.service.fetch_whole_image.return_value = b"<html>error</html>"
            b.service.process_whole_image.side_effect = BrokenImage("no image")
            await b.service.process_reading()
            assert health(b).reason == "pipeline_failed"
            await read(b, 12.3, same=True)
        assert health(b).reason == "image_repeated" and "40 min" in health(b).message

    run(tmp_path, monkeypatch, scenario, **FAST_CYCLE)


def test_only_the_time_between_fetches_counts(tmp_path, monkeypatch):
    """If the readings stop, the age check reports that."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        await read(b, 12.3, same=True)
        Clock.advance(2 * HOURS)
        assert health(b).reason == "reading_too_old"

    run(tmp_path, monkeypatch, scenario, **FAST_CYCLE)


def test_restart_starts_the_time_again(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3, times=1)
        await read(b, 12.3, times=8, same=True)
        assert health(b).problem
        b.restart()
        await read(b, 12.3, times=7, same=True)
        assert not health(b).problem
        await read(b, 12.3, same=True)
        assert health(b).reason == "image_repeated"

    run(tmp_path, monkeypatch, scenario, **FAST_CYCLE)


@pytest.mark.parametrize(
    "sections, interval, good, bad",
    [
        ({"trigger": {"mode": "mqtt"}}, HOURS, 12, 13),
        ({**FAST_CYCLE, "health": {"max_reading_age_minutes": 120}}, 1800, 4, 5),
        ({**FAST_CYCLE, "health": {"max_reading_age_minutes": 5}}, 150, 2, 3),
        ({"trigger": {"mode": "both", "cyclic_interval": HOURS}}, HOURS, 3, 4),
    ],
)
def test_the_limit_is_the_one_for_the_age(tmp_path, monkeypatch, sections, interval, good, bad):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3, after=interval)
        await read(b, 12.3, times=good, after=interval, same=True)
        assert not health(b).problem
        await read(b, 12.3, times=bad - good, after=interval, same=True)
        assert health(b).reason == "image_repeated"

    run(tmp_path, monkeypatch, scenario, **sections)


def test_dead_camera_without_a_first_value(tmp_path, monkeypatch):
    """Not reported as many rejections or a wait, but as what it is, on a problem that ends with the image."""

    async def scenario(b):
        await read(b, 12.95)
        await read(b, 12.95, times=8, same=True)
        assert health(b).reason == "image_repeated" and "camera" in b.service.reading_view().status.action
        await read(b, 12.3, times=3)
        assert usage(b) == 12.3 and not health(b).problem

    run(tmp_path, monkeypatch, scenario, **FAST_CYCLE)


# ----- A repeat confirms nothing -----


def test_first_value_from_one_picture(tmp_path, monkeypatch):
    async def scenario(b):
        await read(b, 12.3)
        await read(b, 12.3, times=9, after=MINUTE, same=True)
        assert b.service.previous_value is None and b.sent() == [] and state(b)["status"] == "waiting"
        assert "2 more readings" in status_text(b)
        await read(b, 12.3, times=2)
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario)


def test_first_value_from_a_slow_camera(tmp_path, monkeypatch):
    async def scenario(b):
        await pictures(b, 12.3, 2)
        assert b.service.previous_value is None and not health(b).problem
        assert b.service.consecutive_rejections == 0
        await read(b, 12.3, after=MINUTE)
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario, trigger={"mode": "cyclic", "cyclic_interval": MINUTE})


def test_repeated_rejection_counts_once(tmp_path, monkeypatch):
    async def scenario(b):
        await pictures(b, 12.95, 9)  # the wheel can be turning
        assert b.service.consecutive_rejections == 9 and not health(b).problem
        await read(b, 12.95, after=MINUTE)
        assert health(b).reason == "rejected_repeatedly"

    run(tmp_path, monkeypatch, scenario, health={"max_reading_age_minutes": 60})


def test_failed_fetch_between_two_equal_images(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        for _ in range(5):
            await read(b, 12.4, after=MINUTE, same=True)
            await b.fail("camera", after=MINUTE)
        assert b.service.previous_value == 12.3 and state(b)["findings"] is not None
        await read(b, 12.4, times=1)
        assert b.service.previous_value == 12.3
        await read(b, 12.4)
        assert b.service.previous_value == 12.4

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize(
    "value, needed",
    [
        (12.4, 3),  # doubtful step
        (12.2, 6),  # baseline down
        (12.6, 6),  # baseline up
    ],
)
def test_only_new_pictures_agree(tmp_path, monkeypatch, value, needed):
    async def scenario(b):
        await b.start(12.3)
        await pictures(b, 12.3, 1)
        await pictures(b, value, 1, repeats=20)
        assert usage(b) == 12.3
        rejections = b.service.consecutive_rejections
        assert rejections == (0 if value == 12.4 else 1)
        await pictures(b, value, needed - 2)
        assert usage(b) == b.service.previous_value == 12.3
        await read(b, value, after=MINUTE)
        assert b.service.previous_value == value

    run(tmp_path, monkeypatch, scenario)


def test_meter_without_dials(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read(digits=digits(12), dials=())
        for _ in range(9):
            await b.read(digits=digits(12), dials=(), same=True)
        assert b.service.previous_value is None
        for _ in range(2):
            await b.read(digits=digits(12), dials=())
        assert usage(b) == 12

    run(tmp_path, monkeypatch, scenario, **DIGITS_ONLY)


@pytest.mark.parametrize("repeats", [1, 5])
def test_flow_counts_from_picture_to_picture(tmp_path, monkeypatch, repeats):
    """0.03 m³ in one minute is too fast, in five it is normal use."""

    async def scenario(b):
        await b.start(12.3)
        await pictures(b, 12.3, 1, repeats=repeats)
        await read(b, 12.33, after=MINUTE)
        if repeats == 5:
            assert state(b)["status"] == "ok" and usage(b) == 12.33
        else:
            assert state(b)["status"] == "waiting" and usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario)


def test_refused_flow_is_not_accepted_later_from_the_same_picture(tmp_path, monkeypatch):
    """0.14 m³ after 5 minutes is too fast. The same picture 5 minutes later proves no slower flow."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        await read(b, 12.435)
        assert state(b)["status"] == "waiting"
        await read(b, 12.435, times=10, same=True)
        assert state(b)["status"] == "waiting" and usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario)


def test_repeat_adds_nothing_to_the_rate_history(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await pictures(b, 12.31, 2)
        assert [value for value, _ in b.service.rate_history] == [12.3, 12.31, 12.31]

    run(tmp_path, monkeypatch, scenario)


def test_last_good_reading_goes_on(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.3)
        await read(b, 12.3, after=MINUTE, same=True)
        assert b.service.last_update_time == Clock.now() and health(b).age_seconds == 0

    run(tmp_path, monkeypatch, scenario)


# ----- The same picture counts again when something else has changed -----


def test_same_picture_after_a_reset_counts_once(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.95, times=1)
        await b.service.reset_previous_value()
        await read(b, 12.95, times=5, same=True)
        assert b.service.consecutive_rejections == 1
        await b.service.reset_previous_value()
        await read(b, 12.3, times=5, same=True)
        assert state(b)["status"] == "waiting" and "2 more readings" in status_text(b)
        await read(b, 12.3, times=2)
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario)


def test_same_picture_after_a_manual_value(tmp_path, monkeypatch):
    async def scenario(b):
        await read(b, 12.31)
        await b.start(12.3)
        await read(b, 12.31, same=True)
        assert state(b)["status"] == "ok" and usage(b) == 12.31
        assert [value for value, _ in b.service.rate_history] == [12.3, 12.31]
        await b.start(20.5)
        await read(b, 12.31, times=5, same=True)
        assert b.service.consecutive_rejections == 1

    run(tmp_path, monkeypatch, scenario)


def test_same_picture_after_a_changed_region(tmp_path, monkeypatch):
    """The new result replaces the one of the same picture; it does not count next to it."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.4)
        await read(b, 12.32, same=True)  # another region: at once, as normal use
        assert state(b)["status"] == "ok" and usage(b) == 12.32
        await read(b, 12.42)
        await read(b, 12.52, same=True)
        await read(b, 12.52)
        assert state(b)["status"] != "ok" and usage(b) == 12.32

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("answer", ["reject", None])
def test_declined_reading_of_a_repeat_keeps_the_history(tmp_path, monkeypatch, answer):
    """A repeat adds no entry, so declining it must not remove the one of the reading before."""

    async def scenario(b):
        await b.start(12.3)
        await read(b, 12.31)
        history = list(b.service.rate_history)
        await b.read(digits=digits(12.31), dials=dials(12.31), confidence={"digit_1": 0.5, "digit_2": 0.5}, same=True)
        assert state(b)["status"] == "pending_confirmation"
        await (b.answer(answer) if answer else b.time_out())
        assert b.service.rate_history == history and b.service.previous_value == 12.31

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


def test_declined_picture_is_judged_again(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        unsure = {"confidence": {"digit_1": 0.5, "digit_2": 0.5}}
        await b.read(digits=digits(12.31), dials=dials(12.31), **unsure)
        await b.answer("reject")
        before = b.service.last_update_time
        assert before == Clock.now() - timedelta(minutes=5)
        await b.read(digits=digits(12.31), dials=dials(12.31), same=True)
        assert usage(b) == 12.31 and [v for v, _ in b.service.rate_history] == [12.3, 12.31]

    run(tmp_path, monkeypatch, scenario, **CONFIRM)
