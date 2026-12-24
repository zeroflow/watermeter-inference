"""Service-level tests: alignment failure must short-circuit inference + persist a record.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock

from watermeter.image_pipeline import AlignmentResult
from watermeter.meter_state import MeterState
from watermeter.plausibility import PlausibilityResult
from watermeter.watermeter_service import WatermeterService


def _make_service_with_alignment_failure(alignment_result):
    """Build a WatermeterService whose pipeline always returns the given alignment failure."""
    svc = object.__new__(WatermeterService)
    # Minimal config — process_separate=False routes us through the whole-image path.
    svc.config = {
        "images": {"process_separate": False},
        "alignment": {},
        "inference": {"confidence_threshold": 0.6},
        "low_confidence": {"save_path": "/tmp/lc"},
        "plausibility": {},
        "homeassistant": {"enabled": False},
        "detection": {"digits": {"rois": [{"x": 0.0, "y": 0.0, "width": 0.1, "height": 0.1}]}},
    }

    # MeterState container — use the real init so all fields are populated.
    svc._state = MeterState(ha_publish_enabled=False)

    # _pending_confirmation is a property forwarded to ConfirmationManager
    svc._confirmation_manager = MagicMock()
    svc._confirmation_manager._pending_confirmation = None
    svc.processing_lock = asyncio.Lock()
    svc._failure_store = MagicMock()  # FailureStore is mocked here
    svc._metrics = MagicMock()  # PipelineMetrics mocked (Task 5)
    svc.consecutive_alignment_failures = 0  # __init__ sets this; we bypass __init__ here

    # Pipeline returns (None, AlignmentResult(success=False, ...))
    svc._image_pipeline = MagicMock()
    svc._image_pipeline.process_whole_image = MagicMock(return_value=(None, alignment_result))

    # Inference shouldn't be reached; if it is, the test fails loudly
    svc.run_inference = AsyncMock(side_effect=AssertionError("inference must not run on alignment failure"))
    svc.fetch_whole_image = AsyncMock(return_value=b"fake jpeg bytes")
    svc.publish_to_mqtt = AsyncMock()
    svc._archive_raw_image = MagicMock()  # archive hook is fire-and-forget
    return svc


def test_alignment_failure_short_circuits_inference():
    align = AlignmentResult(
        success=False,
        error_reason="low_confidence",
        failed_marker=2,
        marker_confidences=[0.82, 0.31],
    )
    svc = _make_service_with_alignment_failure(align)

    asyncio.run(svc.process_reading())

    # No inference, no MQTT publish of a value
    svc.run_inference.assert_not_called()
    # State reflects ALIGNMENT_FAILED
    assert svc.current_state.get("status") == "alignment_failed"
    # Failure was persisted with all expected kwargs
    svc._failure_store.record_failure.assert_called_once()
    kwargs = svc._failure_store.record_failure.call_args.kwargs
    assert kwargs.get("reason") == "low_confidence"
    assert kwargs.get("stage") == "alignment"
    assert kwargs.get("failed_marker") == 2
    assert kwargs.get("marker_confidences") == [0.82, 0.31]


def test_alignment_failure_increments_consecutive_failures():
    align = AlignmentResult(success=False, error_reason="insufficient_markers", marker_confidences=[])
    svc = _make_service_with_alignment_failure(align)
    svc.consecutive_alignment_failures = 0

    asyncio.run(svc.process_reading())
    assert svc.consecutive_alignment_failures == 1

    asyncio.run(svc.process_reading())
    assert svc.consecutive_alignment_failures == 2


# ---------------------------------------------------------------------------
# Integration tests for the inference_failed metric path (Task 5 / review fix).
# These verify the production process_reading flow records the metric correctly:
#   - run_inference itself raises  → status="inference_failed" recorded
#   - downstream code raises       → status="inference_failed" NOT recorded
# ---------------------------------------------------------------------------


def _make_service_with_alignment_success():
    """Build a service whose alignment succeeds, so process_reading reaches inference."""
    svc = object.__new__(WatermeterService)
    svc.config = {
        "images": {"process_separate": False},
        "alignment": {},
        "inference": {"confidence_threshold": 0.6},
        "low_confidence": {"save_path": "/tmp/lc"},
        "plausibility": {},
        "homeassistant": {"enabled": False},
        "detection": {"digits": {"rois": [{"x": 0.0, "y": 0.0, "width": 0.1, "height": 0.1}]}},
    }
    svc._state = MeterState(ha_publish_enabled=False)
    svc._confirmation_manager = MagicMock()
    svc._confirmation_manager._pending_confirmation = None
    svc.processing_lock = asyncio.Lock()
    svc._failure_store = MagicMock()
    svc._metrics = MagicMock()
    svc.consecutive_alignment_failures = 0
    svc._stale_notified = False
    svc._data_collector = None
    svc._rate_tracker = MagicMock()
    svc._rate_tracker.add = MagicMock()
    svc._state_store = None

    align_success = AlignmentResult(
        success=True,
        image=MagicMock(),
        marker_confidences=[0.9, 0.92],
    )
    fake_images = {"d1": (b"...", "digits")}

    svc._image_pipeline = MagicMock()
    svc._image_pipeline.process_whole_image = MagicMock(return_value=(fake_images, align_success))

    svc.fetch_whole_image = AsyncMock(return_value=b"fake jpeg bytes")
    svc.publish_to_mqtt = AsyncMock()
    svc._archive_raw_image = MagicMock()
    svc._notify_stale = MagicMock()
    return svc


def test_inference_exception_records_inference_failed():
    """If run_inference raises, the metric must record status='inference_failed'."""
    svc = _make_service_with_alignment_success()

    # The pivotal mock: run_inference raises
    svc.run_inference = AsyncMock(side_effect=RuntimeError("openvino exploded"))

    # Downstream methods that should NOT be called
    svc.calculate_total = MagicMock()
    svc.correct_predictions = MagicMock()
    svc.check_consistency = MagicMock()
    svc.evaluate_plausibility = MagicMock()

    asyncio.run(svc.process_reading())

    # inference_failed was recorded exactly once
    inference_failed_calls = [
        c for c in svc._metrics.record_reading.call_args_list if c.kwargs.get("status") == "inference_failed"
    ]
    assert (
        len(inference_failed_calls) == 1
    ), f"Expected exactly one inference_failed call, got: {svc._metrics.record_reading.call_args_list}"
    # No "ok" or "alignment_failed" recorded for this reading
    ok_calls = [c for c in svc._metrics.record_reading.call_args_list if c.kwargs.get("status") == "ok"]
    assert len(ok_calls) == 0
    # State reflects the failure
    assert svc.current_state["status"] == "inference_failed"
    assert "openvino exploded" in svc.current_state.get("last_inference_error", "")
    # Downstream pipeline steps must not run
    svc.calculate_total.assert_not_called()


def test_post_inference_exception_does_not_record_inference_failed():
    """If a downstream operation (e.g. calculate_total) raises, that's NOT inference_failed."""
    svc = _make_service_with_alignment_success()

    # run_inference returns successfully
    svc.run_inference = AsyncMock(
        return_value={
            "d1": {
                "id": "d1",
                "class": 7,
                "confidence": 0.99,
                "model": "digits",
                "image_bytes": b"",
            }
        }
    )
    # Pivotal mock: calculate_total raises (post-inference downstream failure)
    svc.calculate_total = MagicMock(side_effect=RuntimeError("downstream boom"))
    svc.correct_predictions = MagicMock()
    svc.check_consistency = MagicMock()
    svc.evaluate_plausibility = MagicMock()

    asyncio.run(svc.process_reading())

    # No inference_failed metric recorded — that label is reserved for actual
    # run_inference exceptions.
    inference_failed_calls = [
        c for c in svc._metrics.record_reading.call_args_list if c.kwargs.get("status") == "inference_failed"
    ]
    assert (
        len(inference_failed_calls) == 0
    ), f"Downstream exception must NOT record inference_failed, got: {svc._metrics.record_reading.call_args_list}"
    # Status should be "error" (the catch-all generic), not "inference_failed"
    assert svc.current_state["status"] == "error"


def test_plausibility_rejection_reports_rejected_not_failed():
    """A plausibility rejection must surface as status 'rejected' / pipeline REJECTED, not FAILED."""
    svc = _make_service_with_alignment_success()
    svc.run_inference = AsyncMock(
        return_value={
            "d1": {"id": "d1", "class": 7, "confidence": 0.99, "model": "digits", "image_bytes": b""},
        }
    )
    svc.calculate_total = MagicMock(return_value=(56.3624, {}))
    svc.correct_predictions = MagicMock(return_value=[])
    svc.check_consistency = MagicMock(return_value=[])
    svc.evaluate_plausibility = MagicMock(
        return_value=PlausibilityResult(False, ["Reverse detected: 56.3682 → 56.3624"])
    )
    svc._check_sustained_consumption = MagicMock(return_value=None)
    svc._data_collector = None
    svc.previous_value = 56.3682
    svc._compute_raw_total = MagicMock(return_value=56.40679)

    asyncio.run(svc.process_reading())

    assert svc.current_state["status"] == "rejected"
    assert svc.current_state["pipeline_status"] == "REJECTED"
    assert svc.consecutive_rejections == 1


# ---------------------------------------------------------------------------
# Calibration collection hook: every whole image goes to the session with its alignment outcome
# ---------------------------------------------------------------------------


def test_unaligned_frame_handed_to_calibration_session():
    align = AlignmentResult(success=False, error_reason="low_confidence", marker_confidences=[0.2])
    svc = _make_service_with_alignment_failure(align)
    svc.calibration_session = MagicMock()

    asyncio.run(svc.process_reading())

    svc.calibration_session.on_frame.assert_called_once_with(b"fake jpeg bytes", False)


def test_calibration_session_error_does_not_break_reading():
    align = AlignmentResult(success=False, error_reason="low_confidence", marker_confidences=[0.2])
    svc = _make_service_with_alignment_failure(align)
    svc.calibration_session = MagicMock()
    svc.calibration_session.on_frame.side_effect = OSError("disk full")

    asyncio.run(svc.process_reading())

    assert svc.current_state.get("status") == "alignment_failed"


def test_crop_rois_recorded_with_aligned_reading():
    """The calibration tab must know which ROIs the displayed crops came from (pivot clicks)."""
    svc = _make_service_with_alignment_success()
    roi = {"x": 0.6, "y": 0.6, "width": 0.15, "height": 0.17}
    svc.config["detection"]["analogs"] = {"rois": [roi]}
    svc.calibration_session = MagicMock()
    svc.run_inference = AsyncMock(side_effect=RuntimeError("stop after the crops"))

    asyncio.run(svc.process_reading())

    assert svc.current_state["analog_rois"] == {"analog_1": roi}
