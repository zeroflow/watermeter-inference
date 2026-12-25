"""A value that cannot be stored: used and published at once, a problem, and stored as soon as that works again.

All meter values are invented. The full disk is simulated: writing fails, deleting works.
"""

import asyncio
import errno
import logging
import os
from datetime import datetime

import pytest

from tests.unit.test_lost_value import cannot_be_denied, damage, files, reason
from tests.unit.test_published_value import CONFIRM, UNSURE_DIALS, read, run, stored, usage
from tests.unit.test_reading_after_gap import status_text
from tests.unit.test_reading_loop import async_client
from watermeter import json_files, watermeter_service
from watermeter.persistence import StateStore

NOW = datetime(2026, 1, 5, 12, 0)
CYCLE = "2026-01-05T12:00:00+01:00"
FULL = "No space left on device"


class Disk:
    def __init__(self):
        self.full = False
        self.writes = 0
        self._write = json_files.write_json

    def write_json(self, path, data):
        self.writes += 1
        if self.full:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))
        self._write(path, data)

    def try_directory(self, directory):
        if self.full:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(directory))


@pytest.fixture
def disk(monkeypatch):
    disk = Disk()
    monkeypatch.setattr(json_files, "write_json", disk.write_json)
    monkeypatch.setattr(json_files, "try_directory", disk.try_directory)
    return disk


@pytest.fixture
def store(tmp_path):
    store = StateStore(str(tmp_path / "state.json"))
    store.load()
    return store


# ----- The store -----


def test_later_saves_build_on_what_could_not_be_stored(tmp_path, store, disk):
    store.save(1.0, NOW, published_value=1.0, rate_history=[(1.0, NOW)])
    disk.full = True
    store.save(2.0, NOW, published_value=2.5, rate_history=[(2.0, NOW)], last_reset=CYCLE)
    assert store.error == FULL and stored(tmp_path)["previous_value"] == 1.0
    store.save(2.1, NOW)
    disk.full = False
    store.save(2.2, NOW)
    assert store.error is None
    assert stored(tmp_path) == {
        "previous_value": 2.2,
        "last_update_time": NOW.isoformat(),
        "published_value": 2.5,
        "rate_history": [[2.0, NOW.isoformat()]],
        "last_reset": CYCLE,
    }


def test_retry_stores_the_last_content_once(tmp_path, store, disk):
    store.save(1.0, NOW)
    disk.full = True
    store.save(2.0, NOW)
    store.retry()
    assert store.error == FULL
    disk.full = False
    store.retry()
    assert store.error is None and stored(tmp_path)["previous_value"] == 2.0
    writes = disk.writes
    store.retry()
    assert disk.writes == writes, "nothing is written without a reason"


def test_failed_reset_is_made_up_for(tmp_path, store, disk):
    store.save(1.0, NOW, published_value=1.5, last_reset=CYCLE)
    disk.full = True
    store.clear()
    assert store.error == FULL and stored(tmp_path)["previous_value"] == 1.0
    assert (store.load_published_value(), store.load_last_reset()) == (1.5, CYCLE)
    disk.full = False
    store.retry()
    assert (stored(tmp_path)["previous_value"], stored(tmp_path)["published_value"]) == (None, 1.5)


@cannot_be_denied
def test_file_that_cannot_be_deleted(tmp_path, store):
    store.save(1.0, NOW)
    tmp_path.chmod(0o500)
    try:
        store.clear()
        assert store.error == "Permission denied"
    finally:
        tmp_path.chmod(0o700)
    store.retry()
    assert store.error is None and files(tmp_path) == []


@cannot_be_denied
def test_reset_without_a_file_needs_no_disk(tmp_path, store):
    tmp_path.chmod(0o500)
    try:
        store.clear()
    finally:
        tmp_path.chmod(0o700)
    assert store.error is None


def test_directory_that_cannot_be_created(tmp_path):
    blocker = tmp_path / "data"
    blocker.write_text("a file")
    store = StateStore(str(blocker / "state.json"))
    assert store.load() == (None, None) and store.error and not store.value_lost
    store.save(2.0, NOW)
    assert store.error
    blocker.unlink()
    store.retry()
    assert store.error is None and stored(blocker)["previous_value"] == 2.0


@cannot_be_denied
def test_read_only_directory_is_noticed_at_the_start(tmp_path, store):
    store.save(1.0, NOW)
    (tmp_path / "state.json.damaged").write_text("{")
    before = (tmp_path / "state.json").stat()
    tmp_path.chmod(0o500)
    try:
        store = StateStore(str(tmp_path / "state.json"))
        assert store.load() == (1.0, NOW) and store.error == "Permission denied"
        store.retry()
        assert store.error == "Permission denied"
    finally:
        tmp_path.chmod(0o700)
    store.retry()
    assert store.error is None and (tmp_path / "state.json").stat() == before
    assert files(tmp_path) == ["state.json", "state.json.damaged"], "the test of the directory changes nothing"
    assert len(list(tmp_path.iterdir())) == 2


def test_disk_that_appears_later_keeps_its_file(tmp_path):
    """Before the first value there is nothing to store, so nothing may be overwritten or deleted."""
    blocker = tmp_path / "data"
    blocker.write_text("a file")
    store = StateStore(str(blocker / "state.json"))
    store.load()
    blocker.unlink()
    blocker.mkdir()
    (blocker / "state.json").write_text('{"previous_value": 12.3}')
    store.retry()
    assert store.error is None and stored(blocker) == {"previous_value": 12.3}


def test_loss_is_marked_until_a_value_is_really_stored(tmp_path, disk):
    path = tmp_path / "state.json"
    path.write_text("{")
    store = StateStore(str(path))
    store.load()
    disk.full = True
    store.save(12.3, NOW)
    assert store.error == FULL and not store.value_lost, "a value counts again"
    assert files(tmp_path) == ["state.json.damaged"]
    after_restart = StateStore(str(path))
    assert after_restart.load() == (None, None) and after_restart.value_lost
    disk.full = False
    store.retry()
    assert files(tmp_path) == ["state.json"]


def test_log_names_begin_and_end_once(store, disk, caplog):
    caplog.set_level(logging.INFO)
    disk.full = True
    for _ in range(3):
        store.save(1.0, NOW)
        store.retry()
    disk.full = False
    store.retry()
    store.save(1.0, NOW)
    messages = [(r.levelname, r.getMessage()) for r in caplog.records if "stored" in r.getMessage()]
    assert [level for level, _ in messages] == ["ERROR", "INFO"] and FULL in messages[0][1]


# ----- Whole readings -----


def test_value_is_published_and_the_problem_ends_with_space(tmp_path, monkeypatch, disk):
    async def scenario(b):
        await b.start(12.3)
        disk.full = True
        await read(b, 12.34)
        health = b.service.refresh_health()
        assert usage(b) == 12.34 and stored(tmp_path)["previous_value"] == 12.3
        assert health.reason == "value_not_stored" and FULL in health.message and "restart" in health.message
        assert FULL in status_text(b) and "out of date" not in status_text(b)
        disk.full = False
        await read(b, 12.36)
        assert reason(b) == "ok" and stored(tmp_path)["previous_value"] == 12.36

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("end", ["rejected", "waiting", "camera", "alignment", "recognition", "internal"])
def test_every_reading_that_ends_tries_again(tmp_path, monkeypatch, disk, end):
    async def scenario(b):
        await b.start(12.3)
        disk.full = True
        await read(b, 12.34)
        disk.full = False
        if end in ("rejected", "waiting"):
            await read(b, 11.0 if end == "rejected" else 12.44, after=60)
            assert b.service.current_state["status"] == end
        else:
            await b.fail(end)
        assert stored(tmp_path)["previous_value"] == stored(tmp_path)["published_value"] == 12.34
        assert reason(b) != "value_not_stored"

    run(tmp_path, monkeypatch, scenario)


def test_restart_before_there_is_space(tmp_path, monkeypatch, disk):
    async def scenario(b):
        await b.start(12.3)
        disk.full = True
        await read(b, 12.34)
        b.restart()
        assert b.service.previous_value == 12.3
        assert reason(b) == "value_not_stored", "the older value is not shown as if nothing had happened"
        disk.full = False
        await b.fail("internal")
        b.restart()
        assert reason(b) == "ok" and b.service.previous_value == 12.3

    run(tmp_path, monkeypatch, scenario)


def test_rollover_on_a_full_disk_is_one_cycle(tmp_path, monkeypatch, disk):
    async def scenario(b):
        await b.start(999.9)
        disk.full = True
        await read(b, 0.01)
        cycle = b.sent()[-1]["last_reset"]
        disk.full = False
        await read(b, 0.5, after=1)  # not accepted
        assert b.service.previous_value == 0.01
        b.restart()
        await read(b, 0.02, 0.03)
        assert usage(b) == 0.03 and {m["last_reset"] for m in b.sent() if "last_reset" in m} == {cycle}

    run(tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("answer", ["confirm", "reject", "timeout"])
def test_value_that_waits_for_a_confirmation_is_never_stored(tmp_path, monkeypatch, disk, answer):
    async def scenario(b):
        await b.start(12.3)
        disk.full = True
        await read(b, 12.34)
        assert b.service._pending_confirmation is None
        await read(b, 12.36, **UNSURE_DIALS)
        assert b.service._pending_confirmation
        disk.full = False
        b.service.state_store.retry()
        assert stored(tmp_path)["previous_value"] == 12.34
        await (b.time_out() if answer == "timeout" else b.answer(answer))
        assert stored(tmp_path)["previous_value"] == (12.36 if answer == "confirm" else 12.34)

    run(tmp_path, monkeypatch, scenario, **CONFIRM)


def test_value_entered_after_a_loss_on_a_full_disk(tmp_path, monkeypatch, disk):
    async def scenario(b):
        damage(b, tmp_path)
        assert reason(b) == "value_lost"
        disk.full = True
        await b.start(12.3)
        assert reason(b) == "value_not_stored" and usage(b) == 12.3
        b.restart()
        assert reason(b) == "value_lost", "the entered value is gone too"
        await b.start(12.3)
        disk.full = False
        await read(b, 12.34)
        assert reason(b) == "ok" and files(tmp_path) == ["state.json"]
        b.restart()
        assert reason(b) == "ok" and b.service.previous_value == 12.34

    run(tmp_path, monkeypatch, scenario)


def test_service_starts_without_a_data_directory(tmp_path, monkeypatch):
    (tmp_path / "data").write_text("a file")

    async def scenario(b):
        assert reason(b) == "value_not_stored"
        await b.start(12.3)
        assert usage(b) == 12.3 and reason(b) == "value_not_stored"
        (tmp_path / "data").unlink()
        await read(b, 12.34)
        assert reason(b) == "ok" and stored(tmp_path / "data")["previous_value"] == 12.34

    run(tmp_path, monkeypatch, scenario, persistence={"state_file": str(tmp_path / "data" / "state.json")})


def test_without_persistence_there_is_no_problem(tmp_path, monkeypatch, disk):
    async def scenario(b):
        disk.full = True
        await b.start(12.3)
        await read(b, 12.34)
        assert reason(b) == "ok" and b.service.storage_error is None

    run(tmp_path, monkeypatch, scenario, persistence={"enabled": False})


# ----- The answers -----


def post(tmp_path, monkeypatch, test_client, disk, url, body=None, **sections):
    """Set 12.3, fill the disk and send the request. Returns the answer and the bench."""
    result = []

    async def scenario(b):
        await b.start(12.3)
        monkeypatch.setattr(watermeter_service, "get_service", lambda: b.service)
        disk.full = True
        async with async_client(test_client) as client:
            result.append(await client.post(url, json=body))
        result.append((b.service.previous_value, reason(b), usage(b)))

    run(tmp_path, monkeypatch, scenario, **sections)
    return result


def test_manual_value_on_a_full_disk_is_an_error_but_applies(tmp_path, monkeypatch, test_client, disk):
    answer, after = post(tmp_path, monkeypatch, test_client, disk, "/api/set-value", {"value": 12.5})
    data = answer.json()
    assert answer.status_code == 500 and (data["success"], data["applied"], data["value"]) == (False, True, 12.5)
    assert all(text in data["message"] for text in ("12.5000", FULL, "restart")) and str(tmp_path) not in answer.text
    assert after == (12.5, "value_not_stored", 12.5) and stored(tmp_path)["previous_value"] == 12.3


def test_reset_on_a_full_disk_is_an_error_but_applies(tmp_path, monkeypatch, test_client, disk):
    answer, after = post(tmp_path, monkeypatch, test_client, disk, "/api/reset")
    data = answer.json()
    assert answer.status_code == 500 and (data["success"], data["applied"]) == (False, True)
    assert FULL in data["message"] and "restart" in data["message"]
    assert after == (None, "value_not_stored", 12.3) and stored(tmp_path)["previous_value"] == 12.3


@pytest.mark.parametrize("url, body", [("/api/set-value", {"value": 12.5}), ("/api/reset", None)])
def test_answers_without_persistence_are_unchanged(tmp_path, monkeypatch, test_client, disk, url, body):
    answer, _ = post(tmp_path, monkeypatch, test_client, disk, url, body, persistence={"enabled": False})
    assert answer.status_code == 200 and "applied" not in answer.json()


def test_reset_over_mqtt_shows_the_problem(tmp_path, monkeypatch, disk):
    async def scenario(b):
        await b.start(12.3)
        disk.full = True
        message = type("Message", (), {"topic": b.service.config["mqtt"]["reset_topic"], "payload": b"reset"})
        b.service.on_mqtt_message(b.client, None, message)
        await asyncio.sleep(0.05)
        assert b.service.previous_value is None and reason(b) == "value_not_stored"

    run(tmp_path, monkeypatch, scenario, mqtt={"reset_topic": "meter/reset"})
