"""JSON files under /data: a damaged one is put aside, and a failed save leaves the old file."""

import errno
import json
import os

import pytest

from tests.unit.test_lost_value import cannot_be_denied
from watermeter import json_files
from watermeter.metrics import PipelineMetrics
from watermeter.persistence import FailureStore

EVENT = {"ts": "2026-01-05T12:00:00", "status": "ok"}
GOOD = {
    "metrics.json": {
        "readings_total": {"ok": 3, "alignment_failed": 1, "inference_failed": 0},
        "marker_detection_failures_total": {"M1": 1, "M2": 0},
        "confidence_samples": {"M1": [0.9], "M2": [-0.1, 1]},
        "events": [EVENT],
    },
    "failure_history.json": {"records": [{"reason": "low_confidence"}]},
}


def start(folder, name):
    """Start the owner of the file and return what it knows."""
    path = folder / name
    if name == "metrics.json":
        metrics = PipelineMetrics(path)
        metrics.record_marker_confidence(marker_index=1, confidence=0.9)
        metrics.record_reading(status="ok")
        json.dumps(metrics.snapshot(), allow_nan=False)  # what /api/metrics does
        return metrics.snapshot()["readings_total"]["ok"] - 1
    store = FailureStore(path)
    known = len(store.all_failures())
    store.record_failure(reason="x")
    return known


COUNTS = {name: known for name, known in zip(GOOD, (3, 1))}
every_file = pytest.mark.parametrize("name", GOOD)
TEXT = {
    "empty": b"",
    "cut": b'{"records": [',
    "binary": bytes(range(128, 256)),
    "zeros": b"\0" * 50,
    "deep": b"[" * 100_000,
    "list": b"[]",
    "null": b"null",
    "number": b"3",
}
NAN, HUGE = float("nan"), 10**400
SHAPES = [
    *(("metrics.json", {section: bad}) for section in GOOD["metrics.json"] for bad in (None, 3, "abc")),
    *(("metrics.json", {"readings_total": {"ok": bad}}) for bad in ("x", None, True, NAN, HUGE, [], -1)),
    ("metrics.json", {"marker_detection_failures_total": {"M1": "x"}}),
    *(("metrics.json", {"confidence_samples": {"M1": bad}}) for bad in (None, "abc", 3, ["x"], [NAN], [HUGE], [None])),
    *(("failure_history.json", bad) for bad in ({}, {"records": None}, {"records": "x"}, {"records": ["x"]})),
]


def check_damage(tmp_path, caplog, name, content):
    path, aside = tmp_path / name, tmp_path / f"{name}.damaged"
    path.write_bytes(content)
    aside.write_bytes(b"older copy")
    assert start(tmp_path, name) == 0
    assert aside.read_bytes() == content
    assert json.loads(path.read_text()), "it starts again"
    assert [name in r.getMessage() for r in caplog.records if r.levelname == "WARNING"] == [True]


@every_file
@pytest.mark.parametrize("content", TEXT.values(), ids=TEXT)
def test_unreadable_text_is_put_aside(tmp_path, caplog, name, content):
    check_damage(tmp_path, caplog, name, content)


@pytest.mark.parametrize("name, content", SHAPES, ids=str)
def test_another_structure_is_put_aside(tmp_path, caplog, name, content):
    content = {**GOOD[name], **content} if name == "metrics.json" else content
    check_damage(tmp_path, caplog, name, json.dumps(content).encode())


@every_file
def test_good_file_is_used(tmp_path, name):
    (tmp_path / name).write_text(json.dumps(GOOD[name]))
    assert start(tmp_path, name) == COUNTS[name]
    assert not list(tmp_path.glob("*.damaged"))


@pytest.mark.parametrize(
    "content",
    [
        {},
        {"readings_total": {"ok": 3}},
        {**GOOD["metrics.json"], "from_a_later_release": 1},
        {"events": ["x", {}, {"ts": 5}, {"ts": "yesterday"}, {"ts": "2026-01-05T12:00:00+00:00"}]},
    ],
)
def test_missing_sections_and_single_events_are_no_damage(tmp_path, content):
    (tmp_path / "metrics.json").write_text(json.dumps(content))
    start(tmp_path, "metrics.json")
    assert not list(tmp_path.glob("*.damaged"))


@every_file
def test_missing_file_is_a_first_start(tmp_path, caplog, name):
    assert start(tmp_path, name) == 0
    assert not caplog.records and not list(tmp_path.glob("*.damaged"))


@cannot_be_denied
@every_file
def test_read_only_directory(tmp_path, name):
    (tmp_path / "training").mkdir()
    (tmp_path / name).write_bytes(b"{")
    tmp_path.chmod(0o500)
    try:
        assert start(tmp_path, name) == 0
    finally:
        tmp_path.chmod(0o700)
    assert (tmp_path / name).read_bytes() == b"{" and not list(tmp_path.glob("*.tmp"))


@cannot_be_denied
@every_file
def test_file_without_read_permission_is_not_renamed(tmp_path, name):
    (tmp_path / name).write_text(json.dumps(GOOD[name]))
    (tmp_path / name).chmod(0)
    assert start(tmp_path, name) == 0
    assert not list(tmp_path.glob("*.damaged"))


@every_file
def test_directory_that_cannot_be_created(tmp_path, name):
    (tmp_path / "data").write_text("a file")
    assert start(tmp_path / "data", name) == 0


def full(*_):
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def test_failed_save_leaves_the_old_file_and_nothing_else(tmp_path, monkeypatch):
    path = tmp_path / "sub" / "counts.json"
    json_files.write_json(path, {"a": 1})
    monkeypatch.setattr(json_files.os, "replace", full)
    with pytest.raises(OSError):
        json_files.write_json(path, {"a": 2})
    assert json.loads(path.read_text()) == {"a": 1} and [p.name for p in path.parent.iterdir()] == ["counts.json"]
