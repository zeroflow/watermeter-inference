"""A state file that cannot be read is a lost value, not a first start. All meter values are invented."""

import json
import os
from datetime import datetime

import pytest

from tests.unit.test_first_value import black, nothing_counts
from tests.unit.test_published_value import CONFIRM, UNSURE_DIALS, read, run, stored, usage
from tests.unit.test_reading_after_gap import problem, status_text
from watermeter.persistence import StateStore

TIME = "2026-01-05T11:55:00"
GOOD = {"previous_value": 12.3, "last_update_time": TIME, "published_value": 12.3, "rate_history": [[12.3, TIME]]}
GOOD_BYTES = json.dumps(GOOD).encode()


def with_value(value):
    return json.dumps({**GOOD, "previous_value": value}).encode()


DAMAGED = {
    "empty": b"",
    "cut": GOOD_BYTES[:20],
    "binary": bytes(range(128, 256)),
    "zeros": b"\0" * 200,
    "list": b"[]",
    "null": b"null",
    "number": b"12.3",
    "deep": b"[" * 100000,
    "text as value": with_value("12.3"),
    "true as value": with_value(True),
    "list as value": with_value([12.3]),
    "NaN": with_value(float("nan")),
    "infinite": with_value(float("inf")),
    "negative": with_value(-12.3),
    "too many digits": b'{"previous_value": ' + b"9" * 400 + b"}",
}
every_damage = pytest.mark.parametrize("content", DAMAGED.values(), ids=DAMAGED)
cannot_be_denied = pytest.mark.skipif(os.geteuid() == 0, reason="root may read and write everything")


def files(tmp_path):
    return sorted(p.name for p in tmp_path.glob("state.json*"))


def damage(b, tmp_path, content=DAMAGED["cut"]):
    (tmp_path / "state.json").write_bytes(content)
    b.restart()


def reason(b):
    return b.service.refresh_health().reason


# ----- The file -----


@every_damage
def test_damaged_file_is_kept_aside(tmp_path, caplog, content):
    path = tmp_path / "state.json"
    path.write_bytes(content)
    (tmp_path / "state.json.damaged").write_bytes(b"older copy")
    store = StateStore(str(path))
    assert store.load() == (None, None) and store.value_lost
    assert files(tmp_path) == ["state.json.damaged"]
    assert (tmp_path / "state.json.damaged").read_bytes() == content
    assert [r.levelname for r in caplog.records].count("ERROR") == 1
    assert store.load_published_value() is store.load_last_reset() is None

    store = StateStore(str(path))
    assert store.load() == (None, None) and store.value_lost, "the copy is the marker for the next start"
    store.save(12.3, datetime(2026, 1, 5))
    assert files(tmp_path) == ["state.json"] and not store.value_lost
    assert StateStore(str(path)).load() == (12.3, datetime(2026, 1, 5))


@pytest.mark.parametrize(
    "content",
    [
        None,
        {"previous_value": None, "last_update_time": None},  # the first release, before the first reading
        {"previous_value": 12.3, "last_update_time": TIME},
        {"previous_value": 12, "last_update_time": None},
        {"previous_value": 0, "last_update_time": TIME, "published_value": None},
        {"previous_value": None, "last_update_time": None, "published_value": 12.3, "rate_history": []},  # reset
        GOOD,
        {**GOOD, "last_reset": "2026-01-05T11:55:00+00:00", "from_a_later_release": {}},
    ],
)
def test_files_of_every_release_are_not_damaged(tmp_path, content):
    path = tmp_path / "state.json"
    if content is not None:
        path.write_text(json.dumps(content))
    store = StateStore(str(path))
    value, _ = store.load()
    assert value == (content or {}).get("previous_value") and not store.value_lost
    assert files(tmp_path) == ([] if content is None else ["state.json"])


@pytest.mark.parametrize("time", ["yesterday", 5, [], "2026-01-05T11:55:00+00:00", "0001-01-01T00:00:00"])
def test_unusable_time_keeps_the_value(tmp_path, monkeypatch, time):
    """The next reading is treated like one after a long gap."""

    async def scenario(b):
        assert b.service.previous_value == 12.3 and b.service.last_update_time is None
        assert reason(b) == "ok" and "age of the value is unknown" in status_text(b)
        await read(b, 14.5, times=5)
        assert b.service.previous_value == 12.3
        await read(b, 14.5)
        assert usage(b) == 14.5 and stored(tmp_path)["last_update_time"]

    run(tmp_path, monkeypatch, scenario, {**GOOD, "last_update_time": time})


@pytest.mark.parametrize(
    "side", [{"published_value": "12.3"}, {"published_value": -1}, {"last_reset": 5}, {"rate_history": "x"}]
)
def test_unusable_side_value_keeps_the_value(tmp_path, monkeypatch, side):
    async def scenario(b):
        assert b.service.previous_value == 12.3 and reason(b) == "ok"
        await read(b, 12.34)
        assert usage(b) == 12.34 and "last_reset" not in b.sent()[-1]

    run(tmp_path, monkeypatch, scenario, {**GOOD, **side})


# ----- The problem -----


@every_damage
def test_loss_is_a_problem_until_a_value_is_accepted(tmp_path, monkeypatch, content):
    async def scenario(b):
        damage(b, tmp_path, content)
        for _ in range(2):
            assert reason(b) == "value_lost" and problem(b)
            assert "lost" in status_text(b) and nothing_counts(b)
            b.restart()
        await read(b, 12.34, times=2)
        assert reason(b) == "value_lost" and nothing_counts(b)
        await read(b, 12.34)
        assert reason(b) == "ok" and usage(b) == 12.34 and files(tmp_path) == ["state.json"]
        assert "last_reset" not in b.sent()[-1]
        b.restart()
        assert reason(b) == "ok"

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("value", [12.34, 0.3])
def test_loss_announces_no_new_cycle(tmp_path, monkeypatch, value):
    """What Home Assistant had is unknown, so the first value is no other meter."""

    async def scenario(b):
        await b.start(512.3)
        damage(b, tmp_path, with_value(float("nan")))
        await read(b, value, times=3)
        assert usage(b) == value and "last_reset" not in b.sent()[-1]

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("how", ["by hand", "reset"])
def test_loss_ends_by_hand_or_with_a_reset(tmp_path, monkeypatch, how):
    async def scenario(b):
        damage(b, tmp_path)
        await (b.start(12.95) if how == "by hand" else b.service.reset_previous_value())
        assert reason(b) == "ok" and "state.json.damaged" not in files(tmp_path)
        b.restart()
        assert reason(b) == "ok" and b.service.previous_value == (12.95 if how == "by hand" else None)

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("answer", ["confirm", "reject", "timeout"])
def test_unconfirmed_value_does_not_end_the_loss(tmp_path, monkeypatch, answer):
    async def scenario(b):
        damage(b, tmp_path)
        await read(b, 12.3, times=3, **UNSURE_DIALS)
        assert b.service._pending_confirmation and reason(b) == "value_lost"
        await (b.time_out() if answer == "timeout" else b.answer(answer))
        assert reason(b) == ("ok" if answer == "confirm" else "value_lost")
        b.restart()
        assert reason(b) == ("ok" if answer == "confirm" else "value_lost")

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


def test_first_start_is_no_loss(tmp_path, monkeypatch):
    async def scenario(b):
        assert reason(b) == "ok" and not problem(b)

    run(tmp_path, monkeypatch, scenario)


def test_black_image_after_the_loss(tmp_path, monkeypatch):
    """The finding of the review: 777.8888 from a black image counted, and the right value was refused."""

    async def scenario(b):
        await b.start(12.3)
        damage(b, tmp_path)
        sent = len(b.sent())
        await black(b, times=12)
        assert reason(b) == "value_lost" and len(b.sent()) == sent
        await b.fail("camera")
        assert reason(b) == "pipeline_failed"
        await read(b, 12.32, times=3)
        assert usage(b) == 12.32 and len(b.sent()) == sent + 1 and reason(b) == "ok"

    run(tmp_path, monkeypatch, scenario)


# ----- No permission -----


@cannot_be_denied
def test_directory_without_write_permission(tmp_path):
    (tmp_path / "state.json").write_bytes(DAMAGED["NaN"])
    tmp_path.chmod(0o500)
    try:
        for _ in range(2):  # every start finds the damaged file again
            store = StateStore(str(tmp_path / "state.json"))
            assert store.load() == (None, None) and store.value_lost
            assert store.load_published_value() is None and store.load_rate_history(12.3, 5) == []
        store.save(12.3, datetime(2026, 1, 5))
        assert not store.value_lost, "a value counts now, although it could not be stored"
    finally:
        tmp_path.chmod(0o700)
    assert files(tmp_path) == ["state.json"]


@cannot_be_denied
def test_file_without_read_permission_stays_where_it_is(tmp_path):
    """It can be fine: the next start may be able to read it."""
    path = tmp_path / "state.json"
    path.write_bytes(GOOD_BYTES)
    path.chmod(0)
    store = StateStore(str(path))
    assert store.load() == (None, None) and store.value_lost
    assert files(tmp_path) == ["state.json"]
    path.chmod(0o600)
    store = StateStore(str(path))
    assert store.load()[0] == 12.3 and not store.value_lost
