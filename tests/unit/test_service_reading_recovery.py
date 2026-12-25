"""Service-level tests: published value at the start and reading recovery.
"""

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.unit.test_consecutive_failures import live_camera
from watermeter.image_pipeline import AlignmentResult
from watermeter.meter_state import MeterState
from watermeter.persistence import StateStore
from watermeter.plausibility import PlausibilityChecker
from watermeter.rate_tracker import RateTracker
from watermeter.recognition import ModelLock
from watermeter.watermeter_service import WatermeterService

PLAUSIBILITY = {
    "enable_reverse_detection": True,
    "enable_rate_limit": True,
    "max_rate_per_reading": 0.15,
    "max_rate_per_hour": 1.5,
    "enable_consistency_check": False,
    "reverse_tolerance": 0.002,
    "reanchor_after": 6,
    "reanchor_max_spread": 0.01,
}


def _make_service_with_state(tmp_path, content=None):
    """Service with only its state; what is published over whole sequences is in test_published_value.py."""
    svc = object.__new__(WatermeterService)
    svc.config = {"images": {}, "detection": {"digits": {"count": 3}}, "plausibility": dict(PLAUSIBILITY)}
    svc._state = MeterState(ha_publish_enabled=True)
    svc._state_store = StateStore(str(tmp_path / "state.json"))
    if content is not None:
        (tmp_path / "state.json").write_text(content)
    svc._state.previous_value, svc._state.last_update_time = svc._state_store.load()
    svc._init_published_value()
    return svc


@pytest.mark.parametrize(
    "content, published, after_reset",
    [
        (None, None, False),
        ('{"previous_value": 56.5999, "last_update_time": null}', 56.5999, False),  # older than published_value
        ('{"previous_value": 56.5999, "last_update_time": null, "published_value": 57.0}', 57.0, False),
        ('{"previous_value": null, "last_update_time": null, "published_value": 57.0}', 57.0, True),
        ('{"previous_value": null, "last_update_time": null, "published_value": null}', None, False),
    ],
)
def test_published_value_at_the_start(tmp_path, content, published, after_reset):
    state = _make_service_with_state(tmp_path, content)._state
    assert (state.published_value, state.first_after_reset, state.last_reset) == (published, after_reset, None)


def test_manual_value_counts_without_mqtt(tmp_path):
    svc = _make_service_with_state(tmp_path, '{"previous_value": 56.5999, "last_update_time": null}')
    svc._mqtt = MagicMock(mqtt_client=None, publish_to_mqtt=AsyncMock())
    svc.processing_lock = asyncio.Lock()
    svc._rate_tracker = MagicMock(history=[])
    svc._cancel_confirmation_timer = MagicMock()
    svc._confirmation_manager = MagicMock()
    asyncio.run(svc.set_manual_value(56.5))
    assert svc._state.published_value == svc._state_store.load_published_value() == 56.5


def test_meter_state_reset_keeps_what_home_assistant_has():
    state = MeterState()
    state.reset()
    assert not state.first_after_reset
    state.published_value, state.last_reset = 1.0, "2026-01-05T12:00:00+00:00"
    state.reset()
    assert (state.published_value, state.last_reset, state.first_after_reset) == (1.0, "2026-01-05T12:00:00+00:00", True)


def _make_reading_service(previous_value):
    """Service with real calculate_total + PlausibilityChecker; fetch/inference/publish mocked."""
    svc = object.__new__(WatermeterService)
    svc.config = {
        "images": {"process_separate": False},
        "alignment": {},
        "inference": {"confidence_threshold": 0.6},
        "low_confidence": {"save_path": "/tmp/lc"},
        "plausibility": dict(PLAUSIBILITY),
        "homeassistant": {"enabled": False},
        "detection": {
            "digits": {"count": 3, "rois": [{"x": 0.0, "y": 0.0, "width": 0.1, "height": 0.1}]},
            "analogs": {"count": 4},
        },
    }
    svc._state = MeterState(ha_publish_enabled=False)
    svc._confirmation_manager = MagicMock()
    svc._confirmation_manager._pending_confirmation = None
    svc.processing_lock = asyncio.Lock()
    svc._failure_store = MagicMock()
    svc._metrics = MagicMock()
    svc.consecutive_alignment_failures = 0
    svc._stale_notified = False
    svc._rate_tracker = RateTracker(max_size=25)
    svc._plausibility_checker = PlausibilityChecker(config=svc.config, rate_tracker=svc._rate_tracker)
    svc._state_store = None
    align_ok = AlignmentResult(success=True, image=MagicMock(), marker_confidences=[0.9])
    svc._image_pipeline = MagicMock()
    svc._image_pipeline.process_whole_image = MagicMock(return_value=({"x": (b"", "digits")}, align_ok))
    svc.fetch_whole_image = AsyncMock(side_effect=live_camera())
    svc.publish_to_mqtt = AsyncMock()
    svc._archive_raw_image = MagicMock()
    svc._notify_stale = MagicMock()
    svc.correct_predictions = MagicMock(return_value=[])
    svc.check_consistency = MagicMock(return_value=[])
    svc._check_sustained_consumption = MagicMock(return_value=None)
    svc._should_request_confirmation = MagicMock(return_value=None)
    svc.previous_value = previous_value
    return svc


def _live_predictions(digits=("0", "5", "6"), arrows=("5.2", "9.7", "0.3", "3.2")):
    p = {}
    for i, d in enumerate(digits):
        p[f"digit_{i + 1}"] = {
            "id": f"digit_{i + 1}",
            "class": d,
            "confidence": 0.99,
            "model": "digits",
            "image_bytes": b"",
        }
    for i, a in enumerate(arrows):
        p[f"analog_{i + 1}"] = {
            "id": f"analog_{i + 1}",
            "class": a,
            "confidence": 0.9,
            "model": "arrows",
            "image_bytes": b"",
        }
    return p


def test_live_stuck_sequence_reanchors_after_six_readings():
    """2026-10-04: baseline 56.5999 wrong, true 56.5003 -> 5 rejections, re-anchor on the 6th."""
    svc = _make_reading_service(previous_value=56.5999)
    svc.run_inference = AsyncMock(return_value=_live_predictions())
    statuses = []
    for _ in range(6):
        asyncio.run(svc.process_reading())
        statuses.append(svc.current_state["status"])
    assert statuses[:5] == ["rejected"] * 5
    assert statuses[5] == "warning"
    assert svc.previous_value == pytest.approx(56.5003)
    assert svc.consecutive_rejections == 0
    assert svc.publish_to_mqtt.call_args.args[0] == pytest.approx(56.5003)


def test_forward_gap_after_downtime_reanchors_after_six_readings():
    """2026-10-26: service down for days, baseline 55.3685 vs true 56.5003 -> rejected 5x, caught up on the 6th."""
    svc = _make_reading_service(previous_value=55.3685)
    svc.last_update_time = datetime.now() - timedelta(days=12)
    svc.run_inference = AsyncMock(return_value=_live_predictions())
    statuses = []
    for _ in range(6):
        asyncio.run(svc.process_reading())
        statuses.append(svc.current_state["status"])
    assert statuses[:5] == ["rejected"] * 5
    assert statuses[5] == "warning"
    assert svc.previous_value == pytest.approx(56.5003)
    assert svc.consecutive_rejections == 0
    assert svc.publish_to_mqtt.call_args.args[0] == pytest.approx(56.5003)


def test_jitter_holds_previous_value():
    svc = _make_reading_service(previous_value=56.5004)
    svc.run_inference = AsyncMock(return_value=_live_predictions())  # reads 56.5003
    asyncio.run(svc.process_reading())
    assert svc.current_state["status"] == "warning"
    assert svc.previous_value == pytest.approx(56.5004)


def test_unresolvable_reading_is_rejected_without_crash():
    """Review focus 4: NAN that can't be resolved -> rejected; STUCK message must not crash on None."""
    svc = _make_reading_service(previous_value=56.5000)
    svc.consecutive_rejections = 10  # beyond max -> STUCK message path
    svc.run_inference = AsyncMock(
        return_value=_live_predictions(digits=("0", "8", "NAN"), arrows=("1.0", "0.0", "0.0", "0.0"))
    )
    asyncio.run(svc.process_reading())
    assert svc.current_state["status"] == "rejected"
    assert any("inconsistent" in w for w in svc.current_state["last_rejected_reasons"])
    assert any("STUCK" in w for w in svc.current_state["warnings"])


def test_unresolvable_readings_without_previous_value_reach_stuck_without_crash():
    """Final review I3: first boot / after reset, a NAN digit is unresolvable and previous_value is None."""
    svc = _make_reading_service(previous_value=None)
    svc.run_inference = AsyncMock(
        return_value=_live_predictions(digits=("0", "5", "NAN"), arrows=("1.0", "0.0", "0.0", "0.0"))
    )
    for _ in range(svc.max_consecutive_rejections + 1):
        asyncio.run(svc.process_reading())
        assert svc.current_state["status"] == "rejected"
    stuck = [w for w in svc.current_state["warnings"] if "STUCK" in w]
    assert stuck and "Previous value: none" in stuck[0]


def test_reset_clears_reanchor_candidates():
    svc = _make_reading_service(previous_value=56.5999)
    svc.run_inference = AsyncMock(return_value=_live_predictions())
    for _ in range(5):  # one short of re-anchoring
        asyncio.run(svc.process_reading())
    svc._plausibility_checker.reset_reanchor()
    svc.previous_value = 56.5999
    asyncio.run(svc.process_reading())
    assert svc.current_state["status"] == "rejected"


def test_unresolvable_rejection_keeps_displayed_total():
    """Fix round 1: a None total must not blank current_state["total_value"] (dashboard 'No data')."""
    svc = _make_reading_service(previous_value=56.5)
    svc.current_state["total_value"] = 56.5
    svc.run_inference = AsyncMock(
        return_value=_live_predictions(digits=("0", "8", "NAN"), arrows=("1.0", "0.0", "0.0", "0.0"))
    )
    asyncio.run(svc.process_reading())
    assert svc.current_state["status"] == "rejected"
    assert svc.current_state["total_value"] == 56.5
    assert svc.current_state["last_rejected_value"] is None
    assert svc.current_state["last_rejected_reasons"]


def test_unresolvable_reading_keeps_reanchor_candidates():
    """A frame that cannot be resolved says nothing about the baseline: the agreeing readings before it still count."""
    svc = _make_reading_service(previous_value=56.5999)
    svc.run_inference = AsyncMock(return_value=_live_predictions())
    for _ in range(5):
        asyncio.run(svc.process_reading())
    svc.run_inference = AsyncMock(
        return_value=_live_predictions(digits=("0", "8", "NAN"), arrows=("1.0", "0.0", "0.0", "0.0"))
    )
    asyncio.run(svc.process_reading())
    assert svc.current_state["status"] == "rejected" and svc.previous_value == pytest.approx(56.5999)
    svc.run_inference = AsyncMock(return_value=_live_predictions())
    asyncio.run(svc.process_reading())
    assert svc.previous_value == pytest.approx(56.5003)


def test_set_manual_value_resets_reanchor_candidates():
    """The real set_manual_value must clear re-anchor candidates."""
    svc = _make_reading_service(previous_value=56.5999)
    svc._cancel_confirmation_timer = MagicMock()
    svc.run_inference = AsyncMock(return_value=_live_predictions())
    for _ in range(5):
        asyncio.run(svc.process_reading())
    assert svc.consecutive_rejections == 5
    asyncio.run(svc.set_manual_value(56.5999))
    asyncio.run(svc.process_reading())
    assert svc.current_state["status"] == "rejected"
    assert svc.previous_value == pytest.approx(56.5999)


@pytest.mark.parametrize("correction_enabled", [False, True])
def test_run_inference_keeps_bin_width_and_read_digit(monkeypatch, correction_enabled):
    """What the total needs besides the class must survive into the per-position predictions."""
    arrow = {"class": "3.0", "confidence": 0.9, "bin_width": 1.0}
    digit = {"class": "5", "confidence": 0.9, "digit": None}
    inference = MagicMock(lock=ModelLock())
    inference.predict_from_bytes = MagicMock(side_effect=lambda model, _b, **_kw: dict(arrow if model == "arrows" else digit))
    inference.predict_detailed_from_bytes = MagicMock(
        side_effect=lambda model, _b, top_k, **_kw: [dict(arrow if model == "arrows" else digit)]
    )
    monkeypatch.setitem(WatermeterService.run_inference.__globals__, "get_inference_service", lambda: inference)
    svc = object.__new__(WatermeterService)
    svc.config = {"correction": {"enabled": correction_enabled, "top_k": 3}}

    predictions = asyncio.run(svc.run_inference({"analog_1": (b"a", "arrows"), "digit_1": (b"d", "digits")}))

    assert predictions["analog_1"]["bin_width"] == 1.0
    assert "bin_width" not in predictions["digit_1"]
    assert predictions["digit_1"]["digit"] is None and "digit" not in predictions["analog_1"]
