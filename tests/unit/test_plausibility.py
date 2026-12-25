"""Unit tests for PlausibilityChecker — consistency and plausibility validation.

Tests the extracted PlausibilityChecker class directly.
"""

from datetime import datetime, timedelta

import pytest

from watermeter.plausibility import PlausibilityChecker
from watermeter.rate_tracker import RateTracker


@pytest.fixture
def config():
    return {
        'images': {'process_separate': False},
        'detection': {
            'digits': {'count': 3},
            'analogs': {'count': 4},
        },
        'plausibility': {
            'enable_reverse_detection': True,
            'enable_rate_limit': True,
            'max_rate_per_reading': 1.0,
            'max_rate_per_hour': 5.0,
            'enable_consistency_check': True,
        },
    }


@pytest.fixture
def rate_tracker():
    return RateTracker(max_size=25)


@pytest.fixture
def checker(config, rate_tracker):
    return PlausibilityChecker(config=config, rate_tracker=rate_tracker)


# ---------------------------------------------------------------------------
# check_consistency tests
# ---------------------------------------------------------------------------

class TestCheckConsistency:
    def test_no_warnings_consistent(self, checker):
        """All positions consistent -> empty warnings."""
        predictions = {
            'digit_1': {'id': 'digit_1', 'class': '1', 'confidence': 0.9, 'model': 'digits'},
            'digit_2': {'id': 'digit_2', 'class': '3', 'confidence': 0.9, 'model': 'digits'},
            'digit_3': {'id': 'digit_3', 'class': '2', 'confidence': 0.9, 'model': 'digits'},
            'analog_1': {'id': 'analog_1', 'class': '2.0', 'confidence': 0.9, 'model': 'arrows'},
            'analog_2': {'id': 'analog_2', 'class': '2.0', 'confidence': 0.9, 'model': 'arrows'},
            'analog_3': {'id': 'analog_3', 'class': '4.0', 'confidence': 0.9, 'model': 'arrows'},
            'analog_4': {'id': 'analog_4', 'class': '1.0', 'confidence': 0.9, 'model': 'arrows'},
        }
        warnings = checker.check_consistency(predictions)
        assert warnings == []

    def test_inconsistency_detected(self, checker):
        """Half/upper mismatch -> warning."""
        predictions = {
            'digit_1': {'id': 'digit_1', 'class': '1', 'confidence': 0.9, 'model': 'digits'},
            'digit_2': {'id': 'digit_2', 'class': '3', 'confidence': 0.9, 'model': 'digits'},
            'digit_3': {'id': 'digit_3', 'class': '2', 'confidence': 0.9, 'model': 'digits'},
            'analog_1': {'id': 'analog_1', 'class': '3.0', 'confidence': 0.9, 'model': 'arrows'},
            'analog_2': {'id': 'analog_2', 'class': '7.0', 'confidence': 0.9, 'model': 'arrows'},
            'analog_3': {'id': 'analog_3', 'class': '4.0', 'confidence': 0.9, 'model': 'arrows'},
            'analog_4': {'id': 'analog_4', 'class': '1.0', 'confidence': 0.9, 'model': 'arrows'},
        }
        warnings = checker.check_consistency(predictions)
        assert len(warnings) == 1
        assert "analog_1" in warnings[0]
        assert "analog_2" in warnings[0]

    def test_consistency_disabled(self, checker):
        """enable_consistency_check=False -> empty warnings."""
        checker.config['plausibility']['enable_consistency_check'] = False
        predictions = {
            'analog_1': {'id': 'analog_1', 'class': '3.0', 'confidence': 0.9, 'model': 'arrows'},
            'analog_2': {'id': 'analog_2', 'class': '7.0', 'confidence': 0.9, 'model': 'arrows'},
        }
        assert checker.check_consistency(predictions) == []

    def test_nan_and_error_skipped(self, checker):
        """NAN/ERROR positions are skipped."""
        predictions = {
            'digit_1': {'id': 'digit_1', 'class': 'NAN', 'confidence': 0.1, 'model': 'digits'},
            'digit_2': {'id': 'digit_2', 'class': '3', 'confidence': 0.9, 'model': 'digits'},
        }
        warnings = checker.check_consistency(predictions)
        assert warnings == []


# ---------------------------------------------------------------------------
# validate_plausibility tests
# ---------------------------------------------------------------------------

class TestValidatePlausibility:
    def test_first_value_needs_three_readings(self, checker, rate_tracker):
        """No previous value -> wait for agreeing readings, then add to rate history."""
        first = {"new_value": 100.3, "previous_value": None, "last_update_time": None}
        assert not any(checker.validate_plausibility(**first)[0] for _ in range(2))
        assert len(rate_tracker) == 0
        is_valid, warnings = checker.validate_plausibility(**first)
        assert is_valid is True
        assert warnings == []
        assert len(rate_tracker) == 1

    def test_reverse_detected(self, checker):
        """New value < previous -> reject."""
        is_valid, warnings = checker.validate_plausibility(
            new_value=99.0, previous_value=100.0, last_update_time=datetime.now(),
        )
        assert is_valid is False
        assert any("Reverse" in w for w in warnings)

    def test_reverse_detection_disabled(self, checker):
        """Reverse disabled -> accept even if new < previous."""
        checker.config['plausibility']['enable_reverse_detection'] = False
        is_valid, warnings = checker.validate_plausibility(
            new_value=99.0, previous_value=100.0, last_update_time=datetime.now(),
        )
        assert is_valid is True

    def test_rate_per_reading_exceeded(self, checker):
        """Change per reading exceeds max -> reject."""
        is_valid, warnings = checker.validate_plausibility(
            new_value=102.0, previous_value=100.0, last_update_time=datetime.now(),
        )
        assert is_valid is False
        assert any("per reading" in w for w in warnings)

    def test_rate_per_hour_spike_warning(self, checker, rate_tracker):
        """Rate per hour exceeded but no history -> warn but accept."""
        now = datetime.now()
        for expected in (False, False, True):
            is_valid, warnings = checker.validate_plausibility(
                new_value=100.8, previous_value=100.0,
                last_update_time=now - timedelta(minutes=5),
            )
            assert is_valid is expected
        # 0.8 in 5 min = 9.6/h > 5.0 max, but no history -> three readings must agree, then warn + accept
        assert is_valid is True
        assert any("high" in w.lower() for w in warnings)

    def test_normal_reading_accepted(self, checker, rate_tracker):
        """Normal forward reading within limits -> accept."""
        now = datetime.now()
        is_valid, warnings = checker.validate_plausibility(
            new_value=100.52, previous_value=100.0,
            last_update_time=now - timedelta(hours=1),
        )
        assert is_valid is True

    def test_rate_check_disabled(self, checker):
        """Rate limit disabled -> large jump accepted."""
        checker.config['plausibility']['enable_rate_limit'] = False
        now = datetime.now()
        is_valid, warnings = checker.validate_plausibility(
            new_value=200.0, previous_value=100.0,
            last_update_time=now - timedelta(hours=1),
        )
        assert is_valid is True
        assert warnings == []


class TestEvaluateJitterAndReanchor:
    """Jitter band (reverse_tolerance) and re-anchoring after consistent lower readings."""

    @pytest.fixture
    def cfg(self, config):
        config['plausibility'].update({'reverse_tolerance': 0.002, 'reanchor_after': 3, 'reanchor_max_spread': 0.01})
        return config

    @pytest.fixture
    def chk(self, cfg, rate_tracker):
        return PlausibilityChecker(config=cfg, rate_tracker=rate_tracker)

    def test_small_decrease_is_held_not_rejected(self, chk):
        r = chk.evaluate(56.5990, 56.5999, datetime.now())
        assert r.is_valid is True
        assert r.baseline == 56.5999
        assert any("jitter" in w for w in r.warnings)

    def test_decrease_at_tolerance_boundary_is_held(self, chk):
        r = chk.evaluate(0.998, 1.0, datetime.now())  # exactly 0.002 lower (1.0 - 0.002 == 0.998 in float)
        assert r.is_valid is True
        assert r.baseline == 1.0

    def test_decrease_beyond_tolerance_rejected(self, chk):
        r = chk.evaluate(56.5903, 56.5999, datetime.now())
        assert r.is_valid is False
        assert any("Reverse" in w for w in r.warnings)

    def test_forward_reading_baseline_is_new_value(self, chk):
        r = chk.evaluate(56.6010, 56.5999, datetime.now() - timedelta(hours=1))
        assert r.is_valid is True
        assert r.baseline == 56.6010
        assert r.reanchored is False

    def test_reanchors_after_consistent_lower_readings(self, chk, rate_tracker):
        rate_tracker.add(56.59)
        rate_tracker.add(56.5999)
        results = [chk.evaluate(56.5003, 56.5999, datetime.now()) for _ in range(3)]
        assert [r.is_valid for r in results] == [False, False, True]
        last = results[-1]
        assert last.reanchored is True
        assert last.baseline == 56.5003
        assert any("Re-anchoring" in w for w in last.warnings)
        assert len(rate_tracker) == 0  # rate history reset on re-anchor

    def test_inconsistent_lower_readings_do_not_reanchor(self, chk):
        values = [56.50, 56.53, 56.50, 56.53]
        results = [chk.evaluate(v, 56.5999, datetime.now()) for v in values]
        assert not any(r.is_valid for r in results)

    def test_accepted_reading_resets_reanchor_sequence(self, chk):
        chk.evaluate(56.5003, 56.5999, datetime.now())
        chk.evaluate(56.5003, 56.5999, datetime.now())
        chk.evaluate(56.6100, 56.5999, datetime.now() - timedelta(hours=1))  # accepted
        r = chk.evaluate(56.5003, 56.6100, datetime.now())
        assert r.is_valid is False

    def test_reanchor_disabled_with_zero(self, chk, cfg):
        cfg['plausibility']['reanchor_after'] = 0
        results = [chk.evaluate(56.5003, 56.5999, datetime.now()) for _ in range(10)]
        assert not any(r.is_valid for r in results)

    def test_forward_gap_after_downtime_reanchors(self, chk, rate_tracker):
        """Consistent higher readings after long downtime -> baseline catches up instead of freezing."""
        rate_tracker.add(57.30)
        last_accept = datetime.now() - timedelta(days=12)
        values = [58.5328, 58.6146, 58.5145]  # 0.1-dial flips stay within max_rate_per_reading
        results = [chk.evaluate(v, 57.3685, last_accept) for v in values]
        assert [r.is_valid for r in results] == [False, False, True]
        last = results[-1]
        assert last.reanchored is True
        assert last.baseline == 58.5145  # lowest of the run, so the next reading is not a reverse
        assert any("Re-anchoring" in w for w in last.warnings)
        assert len(rate_tracker) == 0

    def test_forward_gap_too_large_for_elapsed_time_stays_rejected(self, chk):
        """A jump the downtime cannot explain (2 m³ in 10 min at max 5 m³/h) never re-anchors."""
        last_accept = datetime.now() - timedelta(minutes=10)
        results = [chk.evaluate(102.0, 100.0, last_accept) for _ in range(10)]
        assert not any(r.is_valid for r in results)

    def test_forward_run_restarts_on_inconsistent_reading(self, chk):
        last_accept = datetime.now() - timedelta(days=1)
        values = [110.0, 110.0, 120.0, 110.0]  # 120 breaks the run, 110 starts a new one
        results = [chk.evaluate(v, 100.0, last_accept) for v in values]
        assert not any(r.is_valid for r in results)

    @pytest.mark.parametrize("value, moves", [(110.0, True), (100.0 + 24 * 5 + 1, False)])
    def test_forward_reanchor_counts_an_unknown_time_as_a_day(self, chk, value, moves):
        results = [chk.evaluate(value, 100.0, None) for _ in range(3)]
        assert [r.is_valid for r in results] == [False, False, moves]

    def test_forward_reanchor_disabled_with_zero(self, chk, cfg):
        cfg['plausibility']['reanchor_after'] = 0
        last_accept = datetime.now() - timedelta(days=1)
        results = [chk.evaluate(110.0, 100.0, last_accept) for _ in range(10)]
        assert not any(r.is_valid for r in results)

    def test_reset_clears_forward_run(self, chk):
        last_accept = datetime.now() - timedelta(days=1)
        chk.evaluate(110.0, 100.0, last_accept)
        chk.evaluate(110.0, 100.0, last_accept)
        chk.reset_reanchor()
        assert chk.evaluate(110.0, 100.0, last_accept).is_valid is False

    def test_missing_new_keys_use_defaults(self, checker):
        # fixture config has no reverse_tolerance/reanchor keys -> defaults 0.002 / 6 / 0.01
        r = checker.evaluate(99.999, 100.0, datetime.now())
        assert r.is_valid is True and r.baseline == 100.0

    def test_validate_plausibility_wrapper_still_returns_tuple(self, chk):
        assert chk.validate_plausibility(56.5990, 56.5999, datetime.now())[0] is True


class TestRateSpikeWarning:
    """A fast step after normal readings is accepted by the third one, with a warning that names the average rate."""

    @pytest.mark.parametrize(
        ("minutes_ago", "average"),
        [((120, 60), "0.10"), ((60, 60), "N/A")],
        ids=["average rate", "no average, because both entries have the same time"],
    )
    def test_accepted_with_a_warning(self, checker, rate_tracker, minutes_ago, average):
        now = datetime.now()
        for value, minutes in zip((99.9, 100.0), minutes_ago):
            rate_tracker.add(value, now - timedelta(minutes=minutes))
        assert len(rate_tracker) == 2

        for expected in (False, False, True):
            is_valid, warnings = checker.validate_plausibility(100.11, 100.0, now - timedelta(minutes=1))
            assert is_valid is expected

        assert is_valid is True
        assert len(warnings) == 1
        assert warnings[0].startswith("Rate spike: ")
        assert f"(avg: {average}, max: " in warnings[0]
