"""Unit tests for persistence.py - StateStore."""

import json
from datetime import datetime, timedelta

import pytest

from watermeter.persistence import StateStore


class TestStateStore:
    """Tests for StateStore save/load/clear cycle."""

    def test_save_and_load(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        now = datetime(2025, 6, 15, 12, 30, 0)
        store.save(123.456, now)

        value, ts = store.load()
        assert value == 123.456
        assert ts == now

    def test_load_no_file(self, tmp_path):
        store = StateStore(str(tmp_path / "nonexistent.json"))
        value, ts = store.load()
        assert value is None
        assert ts is None

    def test_save_none_values(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(None, None)

        value, ts = store.load()
        assert value is None
        assert ts is None

    def test_clear(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(42.0, datetime.now())
        store.clear()

        value, ts = store.load()
        assert value is None
        assert ts is None

    def test_clear_no_file(self, tmp_path):
        """Clear on nonexistent file should not raise."""
        store = StateStore(str(tmp_path / "nope.json"))
        store.clear()  # should not raise

    def test_atomic_write(self, tmp_path):
        """Verify save uses atomic write (no .tmp files left behind)."""
        store = StateStore(str(tmp_path / "state.json"))
        store.save(1.0, datetime.now())

        files = list(tmp_path.iterdir())
        assert len(files) == 1
        assert files[0].name == "state.json"

    def test_corrupted_file_returns_none(self, tmp_path):
        """Loading a corrupted JSON file should return (None, None)."""
        state_file = tmp_path / "state.json"
        state_file.write_text("not valid json {{{")

        store = StateStore(str(state_file))
        value, ts = store.load()
        assert value is None
        assert ts is None

    def test_creates_parent_dirs(self, tmp_path):
        deep_path = tmp_path / "a" / "b" / "c" / "state.json"
        store = StateStore(str(deep_path))
        store.save(1.0, datetime.now())

        value, ts = store.load()
        assert value == 1.0

    def test_round_trip_preserves_precision(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(0.123456789, datetime(2025, 1, 1, 0, 0, 0, 123456))

        value, ts = store.load()
        assert value == 0.123456789
        assert ts.microsecond == 123456

    def test_overwrite_existing(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(1.0, datetime(2025, 1, 1))
        store.save(2.0, datetime(2025, 6, 1))

        value, ts = store.load()
        assert value == 2.0
        assert ts == datetime(2025, 6, 1)


class TestPublishedHighWater:
    def test_round_trip(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(56.5003, datetime(2026, 10, 4, 8, 0), published_value=56.5999)
        assert StateStore(str(tmp_path / "state.json")).load_published_value() == 56.5999

    def test_save_without_published_preserves_it(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(56.5003, datetime(2026, 10, 4, 8, 0), published_value=56.5999)
        store.save(56.5010, datetime(2026, 10, 4, 8, 1))
        assert store.load_published_value() == 56.5999
        assert store.load()[0] == 56.5010

    def test_old_state_file_has_no_published_value(self, tmp_path):
        path = tmp_path / "state.json"
        path.write_text('{"previous_value": 1.0, "last_update_time": null}')
        assert StateStore(str(path)).load_published_value() is None


NOW = datetime(2026, 11, 1, 12, 0)
HISTORY = [(1.0, datetime(2026, 11, 1, 11, 0)), (1.2, datetime(2026, 11, 1, 11, 30)), (1.5, NOW)]


def stored_history(tmp_path, entries, previous_value=1.5, max_size=10):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"previous_value": previous_value, "last_update_time": None, "rate_history": entries}))
    return StateStore(str(path)).load_rate_history(previous_value, max_size)


class TestRateHistory:
    def test_round_trip_and_none_keeps_it(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(1.5, NOW, rate_history=HISTORY)
        store.save(1.5, NOW, published_value=1.5)
        store = StateStore(str(tmp_path / "state.json"))
        assert store.load_rate_history(1.5, 10) == HISTORY
        assert store.load_rate_history(1.5, 2) == HISTORY[-2:]
        store.clear()
        assert store.load_rate_history(1.5, 10) == []

    def test_older_versions_find_their_keys_unchanged(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(1.5, NOW, published_value=2.0, rate_history=HISTORY)
        state = json.loads((tmp_path / "state.json").read_text())
        assert state.pop("rate_history")
        assert state == {"previous_value": 1.5, "last_update_time": NOW.isoformat(), "published_value": 2.0}

    def test_state_of_an_older_version(self, tmp_path):
        path = tmp_path / "state.json"
        path.write_text('{"previous_value": 1.5, "last_update_time": "2026-11-01T12:00:00", "published_value": 1.5}')
        store = StateStore(str(path))
        assert store.load_rate_history(1.5, 10) == []
        assert store.load() == (1.5, NOW)

    @pytest.mark.parametrize(
        "bad",
        [
            None,
            5,
            "ab",
            [],
            {},
            {"a": 1, "b": 2},
            [1.1],
            [1.1, "2026-11-01T11:10:00", 3],
            [None, "2026-11-01T11:10:00"],
            ["1.1", "2026-11-01T11:10:00"],
            [True, "2026-11-01T11:10:00"],
            [[1.1], "2026-11-01T11:10:00"],
            [float("nan"), "2026-11-01T11:10:00"],
            [float("inf"), "2026-11-01T11:10:00"],
            [10**400, "2026-11-01T11:10:00"],
            [-1.0, "2026-11-01T11:10:00"],
            [1.6, "2026-11-01T11:10:00"],
            [1.1, None],
            [1.1, 1793531400],
            [1.1, "yesterday"],
            [1.1, "2026-11-01T11:10:00+00:00"],
            [1.1, "2999-01-01T00:00:00"],
        ],
    )
    def test_damaged_entry_is_dropped_and_the_others_stay(self, tmp_path, bad):
        good = [[value, time.isoformat()] for value, time in HISTORY]
        assert stored_history(tmp_path, [good[0], bad, *good[1:]]) == HISTORY
        assert stored_history(tmp_path, [*good, bad]) == HISTORY

    @pytest.mark.parametrize("entries", [None, 5, "text", {"a": 1}, [[]] * 200_000])
    def test_unusable_list(self, tmp_path, entries):
        assert stored_history(tmp_path, entries) == []

    def test_huge_list_keeps_the_newest(self, tmp_path):
        entries = [[1.0, (NOW - timedelta(seconds=n)).isoformat()] for n in range(100_000, 0, -1)]
        history = stored_history(tmp_path, entries, max_size=5)
        assert len(history) == 5 and history[-1][1] == NOW - timedelta(seconds=1)

    def test_times_out_of_order_never_give_a_wrong_rate(self, tmp_path):
        entries = [[value, time.isoformat()] for value, time in reversed(HISTORY)]
        assert stored_history(tmp_path, entries) == [HISTORY[0]]

    @pytest.mark.parametrize("previous", [None, "1.5", float("nan"), float("inf")])
    def test_without_a_usable_previous_value(self, tmp_path, previous):
        assert stored_history(tmp_path, [[1.0, NOW.isoformat()]], previous_value=previous) == []

    @pytest.mark.parametrize("content", ["", "[1, 2]", "not json", '"text"'])
    def test_damaged_file(self, tmp_path, content):
        (tmp_path / "state.json").write_text(content)
        store = StateStore(str(tmp_path / "state.json"))
        assert store.load_rate_history(1.5, 10) == []
        store.save(1.5, NOW, rate_history=HISTORY)
        assert store.load_rate_history(1.5, 10) == HISTORY


class TestPublishedValueAndCycle:
    CYCLE = "2026-01-05T12:00:00+01:00"

    def test_round_trip_and_later_saves_keep_the_cycle(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(0.01, NOW, published_value=0.01, last_reset=self.CYCLE)
        store.save(0.02, NOW)
        assert StateStore(str(tmp_path / "state.json")).load_last_reset() == self.CYCLE

    @pytest.mark.parametrize("extra", ["", ', "last_reset": null', ', "last_reset": 5', ', "last_reset": "soon"'])
    def test_no_usable_cycle(self, tmp_path, extra):
        path = tmp_path / "state.json"
        path.write_text('{"previous_value": 1.5, "last_update_time": null' + extra + "}")
        assert StateStore(str(path)).load_last_reset() is None

    def test_no_key_before_the_first_cycle(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(1.5, NOW, published_value=1.5)
        assert "last_reset" not in json.loads((tmp_path / "state.json").read_text())

    def test_reset_keeps_what_home_assistant_has(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(1.5, NOW, published_value=1.6, rate_history=HISTORY, last_reset=self.CYCLE)
        store.clear()
        assert store.load() == (None, None)
        assert (store.load_published_value(), store.load_last_reset()) == (1.6, self.CYCLE)
        assert json.loads((tmp_path / "state.json").read_text())["rate_history"] == []

    def test_reset_before_the_first_message_leaves_no_file(self, tmp_path):
        store = StateStore(str(tmp_path / "state.json"))
        store.save(1.5, NOW)
        store.clear()
        assert not (tmp_path / "state.json").exists()
