"""The health decision: every reason, both trigger modes, the grace period, manual values and reset."""

import re
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from watermeter.config_utils import load_config_string, validate_config_schema
from watermeter.dial_fit import Contradiction
from watermeter.health import ALIGNMENT_TEXTS, HealthSnapshot, evaluate, format_age, limits_from_config

NOW = datetime(2026, 11, 5, 12, 0, 0)
A1_OFF = Contradiction("A1", "A2", 0.4, "0.1")
CYCLIC = {"trigger": {"mode": "cyclic", "cyclic_interval": 60}}
MQTT = {"trigger": {"mode": "mqtt"}}
HEALTHY = HealthSnapshot(
    pipeline_status="OK", last_good_reading=NOW - timedelta(minutes=1), reading_age_s=60, uptime_s=3 * 86400
)


def ago(**kwargs):
    """Age in seconds."""
    return timedelta(**kwargs).total_seconds()


@pytest.mark.parametrize(
    "changes, config, reason, text",
    [
        ({}, CYCLIC, "ok", "current"),
        ({"setup_missing": "no camera address is set"}, CYCLIC, "setup_incomplete", "no camera address"),
        ({"model_refused": "the dial model x: y"}, CYCLIC, "model_refused", "cannot be used: the dial model x: y."),
        ({"model_refused": "x", "setup_missing": "y"}, CYCLIC, "setup_incomplete", ""),
        ({"pipeline_status": "FAILED", "failure_stage": "camera"}, CYCLIC, "pipeline_failed", "The camera"),
        (
            {"pipeline_status": "FAILED", "failure_stage": "alignment", "failure_detail": "low"},
            CYCLIC,
            "pipeline_failed",
            "aligned: low.",
        ),
        ({"pipeline_status": "FAILED", "failure_stage": "recognition"}, CYCLIC, "pipeline_failed", "recognized"),
        ({"pipeline_status": "FAILED"}, CYCLIC, "pipeline_failed", "unexpected error"),
        (
            {"pipeline_status": "STALE", "failure_stage": "alignment", "consecutive_failures": 12},
            CYCLIC,
            "pipeline_stale",
            "12 times",
        ),
        (
            {"pipeline_status": "STALE", "failure_stage": "camera", "consecutive_failures": 12},
            CYCLIC,
            "pipeline_stale",
            "The camera",
        ),
        ({"pipeline_status": "DEGRADED"}, CYCLIC, "ok", ""),
        ({"pipeline_status": "REJECTED", "consecutive_rejections": 9}, CYCLIC, "ok", ""),
        (
            {"pipeline_status": "REJECTED", "consecutive_rejections": 10, "rejection_reason": "Change too high"},
            CYCLIC,
            "rejected_repeatedly",
            "10 readings were rejected: Change too high.",
        ),
        ({"reading_age_s": ago(minutes=30)}, CYCLIC, "ok", ""),
        ({"reading_age_s": ago(minutes=31)}, CYCLIC, "reading_too_old", "31 min"),
        ({"reading_age_s": ago(minutes=31)}, {"trigger": {"mode": "both"}}, "reading_too_old", "31 min"),
        ({"reading_age_s": ago(hours=2)}, {"trigger": {"mode": "cyclic", "cyclic_interval": 3600}}, "ok", ""),
        ({"reading_age_s": ago(hours=12)}, MQTT, "ok", ""),
        ({"reading_age_s": ago(hours=13)}, MQTT, "reading_too_old", "13 h"),
        ({"reading_age_s": ago(hours=13)}, {}, "reading_too_old", "13 h"),
        (
            {"reading_age_s": ago(minutes=6)},
            {**CYCLIC, "health": {"max_reading_age_minutes": 5}},
            "reading_too_old",
            "6 min",
        ),
        (
            {"consecutive_rejections": 3},
            {**CYCLIC, "health": {"max_consecutive_rejections": 3}},
            "rejected_repeatedly",
            "3",
        ),
        # Never accepted, or reset: the age counts from the start or the reset
        ({"reading_age_s": None}, CYCLIC, "reading_too_old", "3 d"),
        ({"reading_age_s": None, "reset_age_s": ago(minutes=10)}, CYCLIC, "ok", ""),
        ({"reading_age_s": None, "ready_s": ago(minutes=2)}, CYCLIC, "ok", ""),
        ({"reading_age_s": None, "ready_s": ago(minutes=31)}, CYCLIC, "reading_too_old", "31 min"),
        ({"reading_age_s": ago(days=2), "ready_s": ago(minutes=4)}, CYCLIC, "ok", ""),
        ({"reading_age_s": ago(days=2), "ready_s": ago(minutes=5)}, CYCLIC, "reading_too_old", "2 d"),
        ({"reading_age_s": None, "reset_age_s": ago(minutes=40)}, CYCLIC, "reading_too_old", "40 min"),
        # Grace period after a start; other failures are reported at once
        ({"reading_age_s": ago(days=2), "uptime_s": ago(minutes=4)}, CYCLIC, "ok", ""),
        ({"reading_age_s": ago(days=2), "uptime_s": ago(minutes=5)}, CYCLIC, "reading_too_old", "2 d"),
        (
            {"pipeline_status": "FAILED", "failure_stage": "camera", "uptime_s": ago(seconds=5)},
            CYCLIC,
            "pipeline_failed",
            "",
        ),
        (
            {"dials_contradict": Contradiction("A2", "A3", 0.41, "0.01")},
            CYCLIC,
            "dials_contradict",
            "A2 has contradicted A3 by 0.41 in the last 10 readings, so the value can be wrong by 0.01 m³.",
        ),
        # Order of priority
        ({"dials_contradict": A1_OFF, "reading_age_s": ago(minutes=31)}, CYCLIC, "reading_too_old", ""),
        ({"dials_contradict": A1_OFF, "consecutive_rejections": 10}, CYCLIC, "rejected_repeatedly", ""),
        (
            {"dials_contradict": A1_OFF, "pipeline_status": "FAILED", "failure_stage": "camera"},
            CYCLIC,
            "pipeline_failed",
            "camera",
        ),
        ({"dials_contradict": A1_OFF, "storage_error": "disk full"}, CYCLIC, "dials_contradict", ""),
        (
            {
                "setup_missing": "x",
                "pipeline_status": "STALE",
                "consecutive_rejections": 99,
                "reading_age_s": ago(days=9),
            },
            CYCLIC,
            "setup_incomplete",
            "",
        ),
        (
            {"pipeline_status": "STALE", "consecutive_rejections": 99, "reading_age_s": ago(days=9)},
            CYCLIC,
            "pipeline_stale",
            "",
        ),
        ({"consecutive_rejections": 99, "reading_age_s": ago(days=9)}, CYCLIC, "rejected_repeatedly", ""),
        ({"value_lost": True, "reading_age_s": None, "uptime_s": 0}, CYCLIC, "value_lost", "is lost"),
        ({"value_lost": True, "consecutive_rejections": 99, "reading_age_s": None}, CYCLIC, "value_lost", ""),
        ({"value_lost": True, "pipeline_status": "FAILED"}, CYCLIC, "pipeline_failed", ""),
        ({"value_lost": True, "camera_refused": "x"}, CYCLIC, "camera_address_refused", ""),
        ({"value_lost": True, "setup_missing": "x"}, CYCLIC, "setup_incomplete", ""),
        ({"image_unchanged_s": 1800}, CYCLIC, "ok", ""),
        ({"image_unchanged_s": 1801}, CYCLIC, "image_repeated", "The camera has sent the same image for 30 min."),
        ({"image_unchanged_s": 13 * 3600}, MQTT, "image_repeated", "13 h"),
        ({"image_unchanged_s": 9999, "pipeline_status": "FAILED"}, CYCLIC, "pipeline_failed", ""),
        ({"image_unchanged_s": 9999, "value_lost": True}, CYCLIC, "value_lost", ""),
        (
            {"image_unchanged_s": 9999, "consecutive_rejections": 99, "reading_age_s": ago(days=9)},
            CYCLIC,
            "image_repeated",
            "",
        ),
        ({"storage_error": "No space left on device"}, CYCLIC, "value_not_stored", "stored (No space left on device), so"),
        ({"storage_error": "x", "uptime_s": 0, "reading_age_s": None}, CYCLIC, "value_not_stored", "restart"),
        ({"storage_error": "x", "reading_age_s": ago(minutes=31)}, CYCLIC, "reading_too_old", ""),
        ({"storage_error": "x", "consecutive_rejections": 99}, CYCLIC, "rejected_repeatedly", ""),
        ({"storage_error": "x", "image_unchanged_s": 9999}, CYCLIC, "image_repeated", ""),
        ({"storage_error": "x", "value_lost": True}, CYCLIC, "value_lost", ""),
        ({"storage_error": "x", "pipeline_status": "FAILED"}, CYCLIC, "pipeline_failed", ""),
        ({"storage_error": "x", "setup_missing": "x"}, CYCLIC, "setup_incomplete", ""),
    ],
)
def test_reason(changes, config, reason, text):
    result = evaluate(replace(HEALTHY, **changes), limits_from_config(config), NOW)
    assert (result.reason, result.problem) == (reason, reason != "ok")
    assert text in result.message
    assert bool(result.hint) == result.problem


def _alignment_reasons() -> set[str]:
    """Every error reason in the code of the alignment."""
    package = Path(__file__).resolve().parents[2] / "watermeter"
    code = "".join((package / name).read_text() for name in ("image_pipeline.py", "feature_alignment.py"))
    return set(re.findall(r'(?:error_reason=|ReferenceNotUsable\()"(\w+)"', code))


def test_every_alignment_reason_has_a_text():
    assert {"reference_missing", "reference_unusable", "low_confidence", "low_inliers"} <= _alignment_reasons()
    assert set(ALIGNMENT_TEXTS) == _alignment_reasons()


@pytest.mark.parametrize("reason", sorted(_alignment_reasons()))
@pytest.mark.parametrize(
    "status, start",
    [
        ("FAILED", "The camera image could not be aligned: "),
        ("STALE", "The camera image could not be aligned 12 times in a row: "),
    ],
)
def test_alignment_message_is_a_sentence_without_the_code(status, start, reason):
    snapshot = replace(
        HEALTHY, pipeline_status=status, failure_stage="alignment", failure_detail=reason, consecutive_failures=12
    )
    result = evaluate(snapshot, limits_from_config(CYCLIC), NOW)
    assert result.message.startswith(start) and result.message.endswith(".")
    assert reason not in result.message + result.hint and "_" not in result.message
    assert len(result.message) > len(start) + 10 and result.hint.endswith(".")


def test_missing_reference_says_how_to_repair_it():
    snapshot = replace(
        HEALTHY, pipeline_status="FAILED", failure_stage="alignment", failure_detail="reference_missing"
    )
    result = evaluate(snapshot, limits_from_config(CYCLIC), NOW)
    assert result.message == "The camera image could not be aligned: the reference image is missing."
    assert "Take a new reference image on the ROI page, then check that all regions still fit." in result.hint
    assert "alignment.method: template" in result.hint


def test_result_carries_age_and_timezone_aware_time():
    result = evaluate(HEALTHY, limits_from_config(CYCLIC), NOW)
    assert result.age_seconds == 60
    assert datetime.fromisoformat(result.last_good_reading) == HEALTHY.last_good_reading.astimezone()
    assert datetime.fromisoformat(result.last_good_reading).tzinfo is not None


def test_reading_of_unknown_age_counts_from_the_start():
    result = evaluate(replace(HEALTHY, reading_age_s=None), limits_from_config(CYCLIC), NOW)
    assert result.reason == "reading_too_old"
    assert result.age_seconds is None and result.last_good_reading is None


def test_time_in_the_future_is_shown_as_now_minus_the_age():
    result = evaluate(replace(HEALTHY, last_good_reading=NOW + timedelta(days=2)), limits_from_config(CYCLIC), NOW)
    assert result.reason == "ok" and result.age_seconds == 60
    assert datetime.fromisoformat(result.last_good_reading) == (NOW - timedelta(minutes=1)).astimezone()


@pytest.mark.parametrize(
    "seconds, text",
    [(0, "0 s"), (59, "59 s"), (60, "1 min"), (3600, "1 h"), (11100, "3 h 5 min"), (86400, "1 d"), (187200, "2 d 4 h")],
)
def test_format_age(seconds, text):
    assert format_age(seconds) == text


BASE = "images: {digits: [], arrows: []}\nmqtt: {broker: x, port: 1883}\ninference: {confidence_threshold: 0.6}\n"


@pytest.mark.parametrize(
    "extra, valid",
    [
        ("health: {max_reading_age_minutes: 90, max_consecutive_rejections: 4}", True),
        ("health: {max_reading_age_minutes: 0}", False),
        ("health: {max_consecutive_rejections: 0}", False),
        ("homeassistant: {device_id: garden-meter_2}", True),
        ("homeassistant: {device_id: 'a/b'}", False),
    ],
)
def test_config_schema(extra, valid):
    assert validate_config_schema(load_config_string(BASE + extra))["valid"] is valid
