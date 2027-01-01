"""
Water Meter AI Service
Combines image fetching, OpenVINO inference, consistency checks, and MQTT publishing
"""

import asyncio
import base64
import contextlib
import json
import logging
import shutil
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .archive_labels import archive_time, archived_frames
from .arrow_calibration import load_picture
from .calibrated_arrows import analog_rois_from_config, calibration_path, dial_doubts
from .calibration_session import CalibrationSession
from .camera_position import CHANGING, Picture, get_camera_position
from .config_utils import load_runtime_config
from .confirmation import ConfirmationManager
from .correction import CorrectionEngine
from .elapsed import AcceptedAt, flow_seconds, reading_age, seconds_since
from .findings import note, set_warnings
from .health import HealthResult, HealthSnapshot, evaluate, limits_from_config
from .image_pipeline import AlignmentResult, BrokenImage, ImagePipeline
from .inference import get_inference_service
from .json_files import cause
from .leak_detector import LeakDetector
from .log_file import add_log_file
from .meter_state import MeterState
from .metrics import PipelineMetrics
from .mqtt_publisher import RETAINED_QOS, MqttPublisher
from .persistence import FailureStore, StateStore
from .plausibility import PlausibilityChecker, PlausibilityResult
from .position_utils import DialDoubts
from .position_utils import calculate_total as _calculate_total_impl
from .published_value import follow_accepted
from .rate_tracker import RateTracker
from .reading_view import ReadingView, build_view
from .recognition import RecognitionHangs, end_process, recognize_reading
from .scheduling import SchedulingManager, trigger_settings
from .start_models import active_start_models
from .training_images import TrainingImages
from .url_guard import AnswerTooLarge, UrlRefused

logger = logging.getLogger(__name__)


class WatermeterService:
    """Main service for watermeter reading and inference."""

    # Health bookkeeping. Class-level defaults: the tests build bare instances without __init__.
    _recovery_due = False  # a STALE notification was sent and the pipeline was not OK since
    _state_store: Optional[StateStore] = None
    training_images: Optional[TrainingImages] = None
    _models_due = False  # the models of the current config could not be loaded
    _camera_refusal: Optional[Tuple[str, str]] = None  # refused images.src (may hold credentials) and the reason

    # Merging of triggers; only used on the event loop
    _reading_active = False  # a reading runs or waits for the lock
    _reading_due = False  # triggered during the running reading: one more follows
    _picture: Picture | None = None  # what the images of the running reading show; None for separate images

    def __init__(self, config_path: str = "config.yaml"):
        """Initialize the watermeter service."""
        # Load configuration
        self.config = load_runtime_config(config_path)

        # Update logging level from config
        log_level = getattr(logging, self.config["logging"]["level"])
        logging.getLogger().setLevel(log_level)

        add_log_file(self.config["logging"])

        # State management — grouped in MeterState data container
        ha_enabled: bool = self.config["homeassistant"]["enabled"]
        self._state = MeterState(ha_publish_enabled=ha_enabled)

        # Persistence
        persistence_config = self.config.get("persistence", {})
        if persistence_config.get("enabled", False):
            self.state_store = StateStore(persistence_config["state_file"])
            # Load previous state
            self._state.previous_value, self._state.last_update_time = self.state_store.load()
            self._init_published_value()
            # Populate last_published from persisted state (BL-14)
            if self._state.previous_value is not None:
                self._state.current_state["last_published_value"] = self._state.previous_value
                self._state.current_state["last_published_timestamp"] = (
                    self._state.last_update_time.strftime("%H:%M") if self._state.last_update_time else None
                )
                # Full ISO timestamp for age computation in _derive_pipeline_status (Issue #2)
                self._state.current_state["last_published_iso"] = (
                    self._state.last_update_time.isoformat() if self._state.last_update_time else None
                )
        else:
            self.state_store = None
            logger.info("Persistence disabled")

        # Failure history (ring buffer of last N pipeline failures).
        # Co-located with the state file so /data is the single persistence root.
        state_file_path = persistence_config.get("state_file", "/data/state.json")
        failure_history_path = Path(state_file_path).parent / "failure_history.json"
        self._failure_store = FailureStore(failure_history_path)

        # Pipeline observability metrics (Issue #4). Co-located with state file.
        metrics_path = Path(state_file_path).parent / "metrics.json"
        self._metrics = PipelineMetrics(metrics_path)

        # Consecutive alignment failures (separate from consecutive_rejections,
        # which counts plausibility-rejected readings).  Initialized to 0;
        # increments on every fail-closed alignment, resets on success.
        self.consecutive_alignment_failures = 0
        # Edge-trigger latch for the STALE-pipeline MQTT notification.  Set to
        # True the first time the failure counter crosses the configured
        # threshold; cleared on the next successful alignment so a future STALE
        # episode triggers a fresh notification.
        self._stale_notified = False

        # Training images: uncertain ones, and all different ones while the collection is on
        self.training_images = TrainingImages(self.config.get("inference", {}).get("data_collection"))

        # Rate history for plausibility checks
        self._rate_tracker = RateTracker(max_size=self.config["plausibility"].get("rate_history_size", 5))
        if self.state_store:
            self._rate_tracker.restore(
                self.state_store.load_rate_history(self.previous_value, self._rate_tracker.max_size)
            )
            logger.info(f"Restored {len(self._rate_tracker)} rate history entries")

        # Leak detection
        self._leak_detector = LeakDetector(
            rate_tracker=self._rate_tracker,
            config=self.config,
        )

        # Plausibility checking
        self._plausibility_checker = PlausibilityChecker(
            config=self.config,
            rate_tracker=self._rate_tracker,
        )

        # consecutive_rejections, max_consecutive_rejections, and leak_warning
        # are stored in self._state (MeterState); see @property forwarding below.

        # Trigger mode
        self.trigger_mode, self.cyclic_interval = trigger_settings(self.config)

        # Async lock for processing
        self.processing_lock = asyncio.Lock()

        # Image pipeline (fetching, rotation, alignment, ROI extraction)
        self._image_pipeline = ImagePipeline(self.config)

        # Scheduling manager (cyclic loop and stats publishing)
        self._scheduler = SchedulingManager(
            cyclic_interval=self.cyclic_interval,
            process_fn=self._cyclic_reading,
            stats_fn=self.publish_training_stats,
            health_fn=self.update_health,
        )

        # Confirmation manager (BL-07)
        self._confirmation_manager = ConfirmationManager(
            config=self.config,
            rate_tracker=self._rate_tracker,
            meter_state=self._state,
            state_store=self.state_store,
        )

        # MQTT publisher (owns mqtt_client, loop, HA discovery)
        self._mqtt = MqttPublisher(
            config=self.config,
            meter_state=self._state,
            rate_tracker=self._rate_tracker,
            confirmation_manager=self._confirmation_manager,
            on_trigger=self.process_reading,
            on_reset=self.reset_previous_value,
            get_active_model_fn=self._get_active_model_name,
            get_inference_duration_fn=lambda: self._last_inference_duration_ms,
            get_processing_duration_fn=lambda: self._last_processing_duration_s,
            publish_fn=self.publish_to_mqtt,
            get_health_fn=self.refresh_health,
        )

        # Correction engine (BL-04)
        self._correction = CorrectionEngine(self.config)

        # Timing instrumentation (populated by process_reading, published via MQTT)
        self._last_inference_duration_ms: Optional[int] = None
        self._last_processing_duration_s: Optional[float] = None

        # Calibration frame collection + background arrow calibration (calibration tab)
        self.calibration_session = CalibrationSession(
            Path("/data"), get_config=lambda: self.config, on_calibrated=self._on_arrows_calibrated
        )

        # Raw-image archive retention sweep state (see _archive_raw_image).
        # Tracks the date of the last sweep so we only walk the archive dir once per day.
        self._last_sweep_date = None

        logger.info(f"WatermeterService initialized (trigger_mode={self.trigger_mode})")

    # ── MeterState forwarding properties ────────────────────────────────────
    # These bridge the gap left by d2a0705 which moved state fields into
    # self._state (MeterState) without adding @property forwarding on the
    # service itself.  All external call sites and internal methods that
    # reference self.xxx continue to work through these properties.

    @property
    def current_state(self) -> Dict:
        """Getter-only: dict is mutated in-place, never replaced."""
        return self._state.current_state

    @current_state.setter
    def current_state(self, value: Dict) -> None:
        self._state.current_state = value

    @property
    def previous_value(self) -> Optional[float]:
        return self._state.previous_value

    @previous_value.setter
    def previous_value(self, value: Optional[float]) -> None:
        self._state.previous_value = value

    @property
    def last_update_time(self):
        return self._state.last_update_time

    @last_update_time.setter
    def last_update_time(self, value) -> None:
        self._state.last_update_time = value

    @property
    def consecutive_rejections(self) -> int:
        return self._state.consecutive_rejections

    @consecutive_rejections.setter
    def consecutive_rejections(self, value: int) -> None:
        self._state.consecutive_rejections = value

    @property
    def max_consecutive_rejections(self) -> int:
        """Read-only: set once in MeterState.__init__, never reassigned."""
        return self._state.max_consecutive_rejections

    @property
    def leak_warning(self) -> bool:
        return self._state.leak_warning

    @leak_warning.setter
    def leak_warning(self, value: bool) -> None:
        self._state.leak_warning = value

    @property
    def ha_publish_enabled(self) -> bool:
        return self._state.ha_publish_enabled

    @ha_publish_enabled.setter
    def ha_publish_enabled(self, value: bool) -> None:
        self._state.ha_publish_enabled = value

    @property
    def state_store(self):
        return self._state_store

    @state_store.setter
    def state_store(self, value) -> None:
        self._state_store = value
        if hasattr(self, "_confirmation_manager"):
            self._confirmation_manager._state_store = value

    @property
    def storage_error(self) -> Optional[str]:
        """Why the current value, or a reset, could not be stored; None if it is, or if nothing is to be stored."""
        return self.state_store.error if self.state_store else None

    # ── MQTT delegation properties ──────────────────────────────────────────

    @property
    def mqtt_client(self):
        return self._mqtt.mqtt_client

    @mqtt_client.setter
    def mqtt_client(self, value):
        self._mqtt.mqtt_client = value

    @property
    def loop(self):
        return self._mqtt.loop

    @loop.setter
    def loop(self, value):
        self._mqtt.loop = value

    # ── rate_history backward-compat property ───────────────────────────────

    @property
    def rate_history(self):
        """Backward-compat view of _rate_tracker._history (mutable list)."""
        return self._rate_tracker._history

    @rate_history.setter
    def rate_history(self, value):
        """Allow tests to assign a list directly to rate_history."""
        self._rate_tracker._history = list(value)

    # ── MQTT message/connect delegation ─────────────────────────────────────

    def on_mqtt_connect(self, client, userdata, connect_flags, reason_code, properties):
        """Delegate MQTT connect handling to MqttPublisher."""
        self._mqtt.on_connect(client, userdata, connect_flags, reason_code, properties)

    def on_mqtt_message(self, client, userdata, msg):
        """Delegate MQTT message handling to MqttPublisher."""
        self._mqtt.on_message(client, userdata, msg)

    # ── Image pipeline delegation ──────────────────────────────────────────
    # These methods delegate to ImagePipeline. Config is synced before each
    # call so that external code that sets `service.config = ...` directly
    # (e.g. a test) is picked up by the pipeline.

    async def fetch_images(self) -> Dict[str, Tuple[bytes, str]]:
        """Fetch all images from AI-on-the-edge device."""
        self._image_pipeline.config = self.config
        return await self._image_pipeline.fetch_images()

    async def fetch_whole_image(self) -> Optional[bytes]:
        """Fetch the whole source image from AI-on-the-edge device."""
        self._image_pipeline.config = self.config
        return await self._image_pipeline.fetch_whole_image()

    def process_whole_image(self, image_bytes: bytes) -> Tuple[Optional[Dict[str, Tuple[bytes, str]]], AlignmentResult]:
        """Process whole image: rotation, marker alignment, ROI extraction.

        Returns ``(images_dict_or_None, AlignmentResult)``. On alignment failure
        the images dict is ``None`` and callers MUST short-circuit before
        running inference.
        """
        self._image_pipeline.config = self.config
        return self._image_pipeline.process_whole_image(image_bytes)

    def invalidate_marker_cache(self):
        """Clear cached marker templates so they are reloaded on next alignment."""
        self._image_pipeline.invalidate_marker_cache()

    def keep_markers(self) -> None:
        """Readings use the present marker templates until ``invalidate_marker_cache``, even if the files change."""
        self._image_pipeline.keep_markers()

    def _archive_raw_image(self, image_bytes: bytes) -> None:
        """Persist a raw fetched image for offline confidence analysis. Best-effort, never raises.

        After writing, runs a max-age sweep over the archive directory at most once
        per day to delete dated subdirs older than ``alignment.archive_max_age_days``
        (default 7). Sweep failures are logged but never propagate.
        """
        try:
            archive_dir = Path(self.config.get("alignment", {}).get("archive_dir", "/data/raw_archive"))
            now = datetime.now()
            day_dir = archive_dir / now.strftime("%Y-%m-%d")
            day_dir.mkdir(parents=True, exist_ok=True)
            path = day_dir / f"{now.strftime('%H%M%S_%f')}.jpg"
            path.write_bytes(image_bytes)
        except Exception as e:
            logger.warning(f"Failed to archive raw image: {e}")
            return

        # Best-effort retention sweep — only runs on the first archive write of a new day.
        # Any error here must not affect the archive write or the caller.
        today = now.date()
        if self._last_sweep_date is None or self._last_sweep_date != today:
            try:
                self._sweep_old_archive_dirs(archive_dir)
            except Exception as e:
                logger.warning(f"Archive retention sweep failed: {e}")
            # Mark sweep attempted regardless of success — avoids re-walking on every call after a failure.
            self._last_sweep_date = today

    def _sweep_old_archive_dirs(self, archive_dir: Path) -> None:
        """Delete per-day subdirectories older than ``archive_max_age_days``.

        Subdirs whose name does not parse as ``%Y-%m-%d`` are left untouched so we
        never delete unknown content. Errors per-subdir are swallowed via
        ``shutil.rmtree(..., ignore_errors=True)``.
        """
        max_age_days = int(self.config.get("alignment", {}).get("archive_max_age_days", 7))
        cutoff = datetime.now().date() - timedelta(days=max_age_days)
        for sub in archive_dir.iterdir():
            if not sub.is_dir():
                continue
            try:
                sub_date = datetime.strptime(sub.name, "%Y-%m-%d").date()
            except ValueError:
                continue  # leave non-dated subdirs alone
            if sub_date < cutoff:
                shutil.rmtree(sub, ignore_errors=True)

    async def run_inference(self, images: Dict[str, Tuple[bytes, str]]) -> Dict[str, Dict]:
        """Predictions by position, see recognition.py. ``images`` are (image_bytes, image_class) by position."""
        return await recognize_reading(
            get_inference_service(), self.config, images, analog_rois_from_config(self.config), self._picture
        )

    def calculate_total(self, predictions: Dict[str, Dict]) -> Tuple[Optional[float], Dict]:
        """Carry-aware total using the last accepted value as context (None if unresolvable)."""
        seconds = flow_seconds(self._state)
        hours = None if seconds is None else seconds / 3600
        return _calculate_total_impl(self.config, predictions, previous_value=self.previous_value, hours=hours)

    def evaluate_plausibility(self, new_value: float, raw_values: Dict) -> PlausibilityResult:
        """Plausibility verdict plus the baseline to adopt (held / new / re-anchored value)."""
        image = self._state.images.current
        return self._plausibility_checker.evaluate(
            new_value,
            self.previous_value,
            flow_seconds(self._state),
            unread=raw_values.get("unread", ()),
            rolled_over=raw_values.get("rolled_over", False),
            image=image.id if image else None,
            start_model="digits" in active_start_models(self.config),
        )

    def _reset_reanchor_candidates(self) -> None:
        """Drop re-anchor candidates (reset, manual set). The last image counts again."""
        self._state.images.forget_result()
        if hasattr(self, "_plausibility_checker"):
            self._plausibility_checker.reset_reanchor()

    def check_consistency(self, predictions: Dict[str, Dict]) -> List[str]:
        """Check consistency between adjacent positions."""
        return self._plausibility_checker.check_consistency(predictions)

    def validate_plausibility(self, new_value: float) -> Tuple[bool, List[str]]:
        """Validate plausibility of new reading."""
        return self._plausibility_checker.validate_plausibility(
            new_value=new_value,
            previous_value=self.previous_value,
            elapsed_s=flow_seconds(self._state),
        )

    def _check_sustained_consumption(self) -> Optional[str]:
        """Check if the last N consecutive readings all show rate above threshold."""
        return self._leak_detector.check()

    # ── User Confirmation (BL-07) — delegated to ConfirmationManager ───────

    @property
    def _pending_confirmation(self) -> Optional[Dict]:
        return self._confirmation_manager._pending_confirmation

    @_pending_confirmation.setter
    def _pending_confirmation(self, value: Optional[Dict]) -> None:
        self._confirmation_manager._pending_confirmation = value

    @property
    def _confirmation_timer(self) -> Optional[threading.Timer]:
        return self._confirmation_manager._confirmation_timer

    @_confirmation_timer.setter
    def _confirmation_timer(self, value: Optional[threading.Timer]) -> None:
        self._confirmation_manager._confirmation_timer = value

    def _get_confirmation_config(self) -> Dict:
        """Delegate to ConfirmationManager.get_config()."""
        return self._confirmation_manager.get_config()

    def _should_request_confirmation(
        self, total_value: float, warnings: List[str], predictions: Dict[str, Dict]
    ) -> Optional[str]:
        """Delegate to ConfirmationManager.should_request()."""
        return self._confirmation_manager.should_request(total_value, warnings, predictions)

    def _publish_confirmation_request(
        self, total_value: float, warnings: List[str], predictions: Dict[str, Dict], reason: str
    ) -> None:
        """Delegate to ConfirmationManager.publish_request()."""
        self._confirmation_manager.publish_request(
            total_value,
            warnings,
            predictions,
            reason,
            mqtt_client=self.mqtt_client,
            loop=self.loop,
        )

    def _cancel_confirmation_timer(self) -> None:
        """Delegate to ConfirmationManager.cancel_timer()."""
        self._confirmation_manager.cancel_timer()

    def _confirmation_timeout(self) -> None:
        """Route the timeout to the event loop, or execute directly if no loop."""
        if self.loop:
            self.loop.call_soon_threadsafe(self._do_confirmation_timeout)
        else:
            self._do_confirmation_timeout()

    def _do_confirmation_timeout(self) -> None:
        """Delegate to ConfirmationManager._do_timeout()."""
        self._confirmation_manager._do_timeout(self.loop)

    def _handle_confirmation_response(self, payload: str) -> None:
        """Delegate to ConfirmationManager.handle_response()."""
        self._confirmation_manager.handle_response(
            payload,
            loop=self.loop,
            publish_fn=self.publish_to_mqtt,
        )

    def get_confirmation_status(self) -> Optional[Dict]:
        """Delegate to ConfirmationManager.get_status()."""
        return self._confirmation_manager.get_status()

    # ── Value Correction Engine (BL-04) — delegates to CorrectionEngine ────

    def correct_predictions(self, predictions: Dict[str, Dict]) -> List[str]:
        """Delegate to CorrectionEngine."""
        return self._correction.correct_predictions(predictions)

    def _notify_stale(self) -> None:
        """One-shot notification when pipeline transitions into STALE (Task 4).

        Publishes a JSON payload to a dedicated HA event topic.  HA automations
        can forward this to push notifications, email, etc.  Best-effort: never
        raises — notification failure must not block reading processing.

        The latch (``self._stale_notified``) is managed by the caller so this
        helper stays idempotent if invoked directly.
        """
        try:
            if self.mqtt_client is None:
                logger.error(
                    f"STALE pipeline (no MQTT): consecutive_alignment_failures="
                    f"{self.consecutive_alignment_failures}"
                )
                return
            ha_cfg = self.config.get("homeassistant", {})
            topic = ha_cfg.get("event_topic", f"{ha_cfg.get('publish_topic', 'watermeter')}/event")
            payload = {
                "event": "pipeline_stale",
                "consecutive_alignment_failures": self.consecutive_alignment_failures,
                "last_alignment_error": self.current_state.get("last_alignment_error"),
                "timestamp": datetime.now().isoformat(),
            }
            self.mqtt_client.publish(topic, json.dumps(payload), qos=1, retain=False)
            logger.info(f"Pipeline STALE notification published to {topic}")
        except Exception as e:
            logger.error(f"Failed to publish STALE notification: {e}")

    def _notify_recovered(self) -> None:
        """Counterpart of ``_notify_stale``: one event when the pipeline is OK again. Best-effort, never raises."""
        try:
            if self.mqtt_client is None:
                logger.info("Pipeline recovered (no MQTT)")
                return
            ha_cfg = self.config.get("homeassistant", {})
            topic = ha_cfg.get("event_topic", f"{ha_cfg.get('publish_topic', 'watermeter')}/event")
            payload = {"event": "pipeline_recovered", "timestamp": datetime.now().isoformat()}
            self.mqtt_client.publish(topic, json.dumps(payload), qos=1, retain=False)
            logger.info(f"Pipeline recovery notification published to {topic}")
        except Exception as e:
            logger.error(f"Failed to publish recovery notification: {e}")

    def _setup_missing(self) -> Optional[str]:
        """What keeps readings from starting at all, or None."""
        src = str(self.config.get("images", {}).get("src") or "")
        if not src or "192.168.x.x" in src:  # placeholder of the shipped config
            return "no camera address is set"
        if not self.config.get("detection", {}).get("digits", {}).get("rois"):
            return "no digit regions are configured"
        if not get_inference_service().models_loaded and not self._model_refused():
            return "no recognition models are loaded"
        return None

    def _model_refused(self) -> Optional[str]:
        """Which active model exists but cannot be used, and why, or None."""
        inference = get_inference_service()
        return None if inference.models_loaded else next(iter(inference.refusals.values()), None)

    def _camera_refused(self) -> Optional[str]:
        """Why the configured camera address is refused, or None. Obsolete as soon as the address changes."""
        if self._camera_refusal and self._camera_refusal[0] == self.config.get("images", {}).get("src"):
            return self._camera_refusal[1]
        return None

    def refresh_health(self) -> HealthResult:
        """Evaluate the health now and store it in the state for the dashboard and the status API."""
        self._derive_pipeline_status()
        state = self.current_state
        reasons = state.get("last_rejected_reasons") or []
        setup_missing = self._setup_missing()
        if self._state.setup_open and not setup_missing:
            self._state.ready_since = time.monotonic()
        self._state.setup_open = bool(setup_missing)
        health = evaluate(
            HealthSnapshot(
                pipeline_status=state["pipeline_status"],
                last_good_reading=self.last_update_time,
                reading_age_s=reading_age(self._state),
                uptime_s=seconds_since(self._state.started_at),
                reset_age_s=seconds_since(self._state.reset_at),
                ready_s=seconds_since(self._state.ready_since),
                setup_missing=setup_missing,
                camera_refused=self._camera_refused(),
                model_refused=self._model_refused(),
                failure_stage=state.get("failure_stage"),
                failure_detail=state.get("failure_detail"),
                consecutive_failures=self.consecutive_alignment_failures,
                consecutive_rejections=self.consecutive_rejections,
                rejection_reason=reasons[0] if reasons else None,
                waiting_age_s=seconds_since(self._state.waiting_since),
                image_unchanged_s=self._state.images.unchanged_s,
                value_lost=bool(self.state_store and self.state_store.value_lost),
                first_value_by_hand="digits" in active_start_models(self.config),
                storage_error=self.storage_error,
                dials_contradict=self._state.dial_fit.contradiction(self._calibrated_detector()),
            ),
            limits_from_config(self.config),
            datetime.now(),
        )
        state["health"] = health.as_dict()
        state["is_live"] = state["is_live"] and not health.problem
        return health

    def mqtt_connection(self) -> dict:
        """Whether the broker is connected, and if not, why. Neither is known for a moment after a start."""
        connected = bool(self.mqtt_client and self.mqtt_client.is_connected())
        return {"connected": connected, "problem": None if connected else self._mqtt.connection_problem}

    def _calibrated_detector(self) -> Optional[object]:
        """What reads the dials, or None in the other modes. Only for notes: it never fails a reading."""
        try:
            if (self.config.get("inference") or {}).get("arrows_mode") != "calibrated":
                return None
            return get_inference_service().get_classifier("arrows")
        except Exception as e:
            logger.warning(f"The dial detector cannot be watched: {e}")
            return None

    def views_in_use(self) -> set[str]:
        """Views of the camera that the calibration and the collected images belong to."""
        views = set()
        with contextlib.suppress(ValueError):
            if made_for := load_picture(calibration_path(self.config)):
                views.add(made_for.view)
        if self.calibration_session.frames_on_disk():
            views.add(self.calibration_session.view)
        return views

    def start_camera_position(self) -> None:
        """Compare the reference image if it is not known yet. Blocks; never raises, readings go on without it."""
        try:
            session = self.calibration_session
            get_camera_position().start(
                self.views_in_use(),
                collected=session.frames_to_check,
                archived=lambda before: [f for f in archived_frames(self.config) if archive_time(f) < before],
                on_outdated=session.mark_earlier,
            )
            session.camera_changed()
        except Exception as e:
            logger.error(f"The position of the camera could not be checked: {cause(e)}")

    def _dial_doubts(self) -> DialDoubts:
        detector = self._calibrated_detector()
        if detector is None:
            return DialDoubts()
        doubts = dial_doubts(self.config, detector, self.calibration_session.progress)
        return doubts._replace(misfit=self._state.dial_fit.misfit(detector))

    def reading_view(self) -> ReadingView:
        """What Home shows right now, with a fresh health result."""
        health = self.refresh_health()
        return build_view(
            self.current_state,
            self.previous_value,
            self.config,
            health,
            mqtt_connected=self.mqtt_connection()["connected"],
            mqtt_problem=self._mqtt.connection_problem,
            published_value=self._state.published_value,
            confirmation=self.get_confirmation_status(),
            start_models=active_start_models(self.config),
            dial_doubts=self._dial_doubts(),
        )

    def update_health(self) -> None:
        """Evaluate and publish the health. Never raises: it runs in the reading loop and on a timer."""
        try:
            self._mqtt.publish_health(self.refresh_health())
        except Exception as e:
            logger.error(f"Health update failed: {e}")

    def _derive_pipeline_status(self) -> None:
        """Compute pipeline_status, last_valid_reading_age_seconds, and is_live.

        Mutates self.current_state in-place. Idempotent — safe to call multiple
        times in the same processing cycle.

        Status policy (Issue #2):
          - STALE     — consecutive_alignment_failures >= max_consecutive_failures
          - FAILED    — most recent status is alignment_failed or inference_failed
          - REJECTED  — most recent reading was rejected (plausibility check or
                        declined confirmation); alignment and inference worked
          - DEGRADED  — at least one consecutive failure but below threshold
          - unchanged — while a reading runs, the status of the previous one stands
          - OK        — no failures and last status is healthy

        is_live is True only when pipeline_status == "OK".
        """
        # Task 4 will add alignment.max_consecutive_failures to config.yaml.
        # Default to 10 here so this helper is usable before Task 4 lands.
        max_failures = self.config.get("alignment", {}).get("max_consecutive_failures", 10)
        consecutive = self.consecutive_alignment_failures
        last_status = self.current_state.get("status")

        if consecutive >= max_failures:
            pipeline_status = "STALE"
        elif last_status == "processing":
            pipeline_status = self.current_state.get("pipeline_status", "OK")
        elif last_status in ("alignment_failed", "inference_failed", "error"):
            # 'error' is the catch-all status set by process_reading's outer
            # exception handler — same intent as the structured failure modes,
            # so it must surface as FAILED to keep the badge consistent with
            # the inner status pill.
            pipeline_status = "FAILED"
        elif last_status == "rejected":
            pipeline_status = "REJECTED"
        elif consecutive > 0:
            pipeline_status = "DEGRADED"
        else:
            pipeline_status = "OK"

        # Level-tie the STALE-notified latch to the derived status.
        # If we're no longer STALE (recovered, or threshold was raised), re-arm
        # the latch so the next STALE crossing produces a fresh notification.
        if pipeline_status != "STALE":
            self._stale_notified = False

        self.current_state["pipeline_status"] = pipeline_status
        self.current_state["consecutive_alignment_failures"] = consecutive

        age = reading_age(self._state)
        self.current_state["last_valid_reading_age_seconds"] = None if age is None else int(age)

        self.current_state["is_live"] = pipeline_status == "OK"

    def _set_failure(self, stage: Optional[str], detail: Optional[str] = None) -> None:
        """Remember which step failed (a key of ``health.FAILURE_TEXTS``); None after a completed reading."""
        self.current_state["failure_stage"] = stage
        self.current_state["failure_detail"] = detail

    async def process_reading(self) -> Dict:
        """Read the meter. During a running reading this only requests one more and returns at once.

        Any number of requests during a reading are merged into one. The lock is released in between, so a reset or
        a manual value that waits for the running reading is applied before the further one.
        """
        if self._reading_active:
            if not self._reading_due:
                logger.info("A reading is running -- one more follows")
            self._reading_due = True
            return self.current_state
        self._reading_active = True
        try:
            while True:
                await self._read_once()
                self._restart_if_recognition_hangs()
                if not self._reading_due:
                    return self.current_state
        finally:
            self._reading_active = False
            self._reading_due = False

    def _restart_if_recognition_hangs(self) -> None:
        """Only if it has worked before: otherwise a broken driver would restart the container forever."""
        if self.current_state.get("failure_stage") == "recognition_hangs" and get_inference_service().has_worked:
            end_process(self.stop_mqtt)

    async def _cyclic_reading(self) -> None:
        """Reading of the cyclic loop; dropped during another one, because the next tick follows anyway."""
        if self._reading_active:
            logger.info("Cyclic trigger dropped -- a reading is running")
            return
        await self.process_reading()

    async def _read_once(self) -> Dict:
        """
        Main processing workflow:
        1. Fetch images
        2. Run inference
        3. Calculate value
        4. Consistency check
        5. Plausibility check
        6. Report low confidence
        7. Update state and publish
        8. Save training images

        Returns:
            Current state dict
        """
        async with self.processing_lock:
            self._reading_due = False  # requests that arrived before the start are served by this reading

            # If a confirmation is pending, skip processing new readings
            if self._pending_confirmation is not None:
                logger.info("Skipping reading -- confirmation pending for previous reading")
                return self.current_state

            # If no inference models are loaded, exit early
            if not get_inference_service().models_loaded:
                self.current_state["status"] = "no_models"
                message = "No inference models loaded. Train or import models via the Training page."
                set_warnings(self.current_state, [note(message, "no_models")])
                return self.current_state

            # If no digit ROIs are configured, skip processing (fresh install)
            digit_rois = self.config.get("detection", {}).get("digits", {}).get("rois", [])
            if not digit_rois:
                logger.info("Skipping reading -- no digit ROIs configured yet")
                return self.current_state

            t_start = time.monotonic()
            camera_answered = False
            camera_src = self.config["images"].get("src")  # the config can be replaced while this reading runs
            try:
                self._derive_pipeline_status()  # the status that stands while this reading runs
                self.current_state["processing"] = True
                self.current_state["warnings"] = []
                self.current_state["status"] = "processing"

                logger.info("=" * 60)
                logger.info("Starting new water meter reading")
                logger.info("=" * 60)

                # 1. Fetch images (separate or whole image mode)
                process_separate = self.config["images"].get("process_separate", False)

                self._picture = None
                if process_separate:
                    # Fetch individual images from AI-on-the-edge
                    images = await self.fetch_images()
                    if not images:
                        raise Exception("No images fetched")
                    camera_answered = True
                    self._camera_refusal = None
                    names = {*self.config["images"]["digits"], *self.config["images"]["arrows"]}
                    self._state.images.arrived({name: image[0] for name, image in images.items()}, len(names))
                else:
                    # Fetch whole image and extract ROIs
                    whole_image = await self.fetch_whole_image()
                    if not whole_image:
                        raise Exception("Failed to fetch whole image")
                    camera_answered = True
                    self._camera_refusal = None
                    # Optional: archive raw image for offline confidence analysis
                    alignment_cfg = self.config.get("alignment", {})
                    if alignment_cfg.get("archive_raw_images", False):
                        await asyncio.get_running_loop().run_in_executor(None, self._archive_raw_image, whole_image)
                    picture = get_camera_position().picture(self.config)
                    images, alignment = await asyncio.get_running_loop().run_in_executor(
                        None, self.process_whole_image, whole_image
                    )
                    # A new reference image during the alignment: nobody knows which one was used
                    self._picture = picture if picture == get_camera_position().picture(self.config) else CHANGING
                    self._state.images.arrived({"": whole_image})  # not before: a broken answer is a failed fetch
                    await self._feed_calibration_session(whole_image, alignment.success)
                    if alignment.success:
                        # which ROIs the crops of this reading came from (calibration tab pivot clicks)
                        self.current_state["analog_rois"] = analog_rois_from_config(self.config)
                    # Fail-closed: if alignment failed, persist + short-circuit before inference.
                    if not alignment.success:
                        self._failure_store.record_failure(
                            reason=alignment.error_reason,
                            stage="alignment",
                            failed_marker=alignment.failed_marker,
                            marker_confidences=alignment.marker_confidences,
                        )
                        # Pipeline metrics (Issue #4): per-marker failure + confidence + status.
                        if alignment.failed_marker:
                            self._metrics.record_marker_failure(marker_index=alignment.failed_marker)
                        for i, conf in enumerate(alignment.marker_confidences):
                            self._metrics.record_marker_confidence(marker_index=i + 1, confidence=conf)
                        self._metrics.record_reading(status="alignment_failed")
                        self.consecutive_alignment_failures += 1
                        self.current_state["status"] = "alignment_failed"
                        set_warnings(self.current_state, [])
                        self._set_failure("alignment", alignment.error_reason)
                        self.current_state["last_alignment_error"] = alignment.error_reason
                        self.current_state["last_alignment_timestamp"] = datetime.now().isoformat()
                        logger.error(
                            f"Reading discarded: alignment failed ({alignment.error_reason}, "
                            f"failed_marker={alignment.failed_marker}, "
                            f"confidences={alignment.marker_confidences})"
                        )
                        self._derive_pipeline_status()

                        # Edge-trigger STALE notification: fire exactly once on
                        # the boundary, latched until alignment recovers (Task 4).
                        max_fail = self.config.get("alignment", {}).get("max_consecutive_failures", 10)
                        if self.consecutive_alignment_failures >= max_fail and not self._stale_notified:
                            self._notify_stale()
                            self._stale_notified = True
                            self._recovery_due = True
                        return self.current_state

                    # Reset counter and STALE latch only on alignment success.
                    self.consecutive_alignment_failures = 0
                    self._stale_notified = False

                    if not images:
                        raise Exception("No ROIs extracted from whole image")

                # 2. Run inference
                # Wrap in try/except so we can record `inference_failed` ONLY when
                # the inference call itself raises (timeout, model crash, OpenVINO
                # error). Downstream exceptions fall through to the catch-all and
                # do NOT pollute the inference_failed metric (Issue #4 / Task 5).
                t_inf = time.monotonic()
                try:
                    predictions = await self.run_inference(images)
                except Exception as inf_err:
                    hangs = isinstance(inf_err, RecognitionHangs)
                    logger.error(f"Inference failed: {inf_err}", exc_info=not hangs)
                    self.current_state["status"] = "inference_failed"
                    if hangs:
                        self._set_failure("recognition_hangs")
                    else:
                        self._set_failure("recognition", str(inf_err))
                    self.current_state["last_inference_error"] = str(inf_err)
                    set_warnings(self.current_state, [str(inf_err)])
                    try:
                        self._metrics.record_reading(status="inference_failed")
                    except Exception:
                        pass
                    # Fall through to the `finally` block which sets processing
                    # timings + derives pipeline_status. Returning here skips the
                    # remaining happy-path / catch-all branches.
                    return self.current_state
                self._last_inference_duration_ms = round((time.monotonic() - t_inf) * 1000)

                # 3. Calculate total (carry-aware; None when the reading can't be resolved)
                total_value, raw_values = self.calculate_total(predictions)
                correction_warnings: List[str] = []
                consistency_warnings: List[str] = []
                resolution_notes = list(raw_values.get("notes", []))

                if total_value is None:
                    plausibility = PlausibilityResult(
                        is_valid=False, warnings=resolution_notes or ["Reading could not be resolved"]
                    )
                    resolution_notes = []  # already carried as rejection reasons
                else:
                    # 3b. Value correction (BL-04)
                    correction_warnings = self.correct_predictions(predictions)
                    if correction_warnings:
                        total_value, raw_values = self.calculate_total(predictions)
                        resolution_notes = list(raw_values.get("notes", []))
                        logger.info(f"Recalculated total after {len(correction_warnings)} correction(s): {total_value}")

                    # 4. Consistency check
                    consistency_warnings = self.check_consistency(predictions)

                    # 5. Plausibility check
                    if total_value is None:
                        plausibility = PlausibilityResult(is_valid=False, warnings=resolution_notes)
                        resolution_notes = []
                    else:
                        plausibility = self.evaluate_plausibility(total_value, raw_values)

                if total_value is None:
                    self._plausibility_checker.end_wait()

                self._set_failure(None)
                is_valid = plausibility.is_valid
                first_result = self._state.images.judge()  # a repeated image is no further rejection
                if first_result:
                    self._state.dial_fit.observe(self._calibrated_detector(), self.config, raw_values)
                plausibility_warnings = plausibility.warnings
                all_warnings = resolution_notes + correction_warnings + consistency_warnings + plausibility_warnings

                # Leak detection (sustained consumption check)
                leak_msg = self._check_sustained_consumption()
                self.leak_warning = leak_msg is not None
                self.current_state["leak_warning"] = self.leak_warning
                if leak_msg:
                    all_warnings.append(leak_msg)
                    logger.warning(leak_msg)

                # 6. Report low confidence
                threshold = self.config["inference"]["confidence_threshold"]
                low_conf_config = self.config["low_confidence"]

                for pred in predictions.values():
                    if pred["confidence"] < threshold:
                        logger.warning(f"Low confidence: {pred['id']} = {pred['class']} ({pred['confidence']:.3f})")

                        # Add warning if enabled
                        if low_conf_config.get("warn_enabled", True):
                            all_warnings.append(
                                note(
                                    f"Low confidence: {pred['id']} = {pred['class']} ({pred['confidence']*100:.1f}%)",
                                    "low_confidence",
                                    position=pred["id"],
                                    value=str(pred["class"]),
                                    confidence=pred["confidence"],
                                )
                            )

                # 7. Update state
                # Always store predictions (even on error) so images are displayed
                self.current_state["predictions"] = [
                    {
                        "id": pred["id"],
                        "class": pred["class"],
                        "confidence": pred["confidence"],
                        "model": pred["model"],
                        "image_base64": base64.b64encode(pred["image_bytes"]).decode("utf-8"),
                        # Include correction metadata if present
                        **(
                            {
                                "corrected_from": pred["corrected_from"],
                                "corrected_confidence": pred["corrected_confidence"],
                            }
                            if "corrected_from" in pred
                            else {}
                        ),
                    }
                    for pred in predictions.values()
                ]

                if is_valid:
                    # Snapshot state before applying (needed for confirmation revert)
                    prev_value_before = self.previous_value
                    accepted_before = self._state.accepted_at
                    image = self._state.images.current
                    accepted_value = plausibility.baseline if plausibility.baseline is not None else total_value

                    self.previous_value = accepted_value
                    self._state.accepted_at = AcceptedAt.now(image)
                    self.consecutive_rejections = 0  # Reset rejection counter
                    self._state.waiting_since = None

                    # Add to rate history for plausibility checks. The image of the last value shows no further flow
                    repeated = bool(image and accepted_before and accepted_before.image == image)
                    if not repeated:
                        self._rate_tracker.add(accepted_value)

                    self.current_state["total_value"] = accepted_value
                    self.current_state["last_update"] = self.last_update_time.isoformat()
                    self.current_state["status"] = "warning" if all_warnings else "ok"
                    set_warnings(self.current_state, all_warnings)

                    # Track last-published / clear last-rejected (BL-14)
                    self.current_state["last_published_value"] = accepted_value
                    self.current_state["last_published_timestamp"] = self.last_update_time.strftime("%H:%M")
                    # Full ISO timestamp for age computation (Issue #2)
                    self.current_state["last_published_iso"] = self.last_update_time.isoformat()
                    self.current_state["last_rejected_value"] = None
                    self.current_state["last_rejected_timestamp"] = None
                    self.current_state["last_rejected_reasons"] = []

                    logger.info(f"✓ Reading accepted: {accepted_value:.4f} m³")

                    # Check if user confirmation is needed (BL-07)
                    confirmation_reason = self._should_request_confirmation(
                        accepted_value,
                        all_warnings,
                        predictions,
                    )
                    # An unconfirmed value is not stored: a restart goes back to the last confirmed one
                    if not confirmation_reason:
                        rolled_over = raw_values.get("rolled_over", False)
                        follow_accepted(self._state, accepted_value, self.config, rolled_over=rolled_over)
                        self._save_state()
                    if confirmation_reason:
                        # Hold HA publish -- store snapshots for revert on reject/timeout
                        self._pending_confirmation = {
                            "value": accepted_value,
                            "raw_values": raw_values,
                            "warnings": all_warnings,
                            "predictions": predictions,
                            "reason": confirmation_reason,
                            "timestamp": datetime.now(),
                            "previous_value_before": prev_value_before,
                            "accepted_at_before": accepted_before,
                            "in_history": not repeated,
                        }
                        self._publish_confirmation_request(
                            accepted_value,
                            all_warnings,
                            predictions,
                            confirmation_reason,
                        )
                        self.current_state["status"] = "pending_confirmation"
                        logger.info(f"Reading held for confirmation: {confirmation_reason}")
                    else:
                        # Normal path -- publish immediately
                        raw_total = self._compute_raw_total(raw_values)
                        await self.publish_to_mqtt(
                            accepted_value,
                            all_warnings,
                            predictions,
                            leak_warning=self.leak_warning,
                            raw_value=raw_total,
                        )

                    # Pipeline metrics (Issue #4): record successful reading and
                    # confidence trends from the happy path. `alignment` is only
                    # defined in whole-image mode; in separate mode there is no
                    # alignment step, so record only the status.
                    if "alignment" in locals() and alignment is not None:
                        for i, conf in enumerate(alignment.marker_confidences):
                            self._metrics.record_marker_confidence(marker_index=i + 1, confidence=conf)
                    self._metrics.record_reading(status="ok")
                else:
                    # A step that waits is not rejected: it neither counts as a rejection nor ends a row of them
                    waiting = plausibility.waiting
                    if waiting:
                        if self._state.waiting_since is None:
                            self._state.waiting_since = time.monotonic()
                    elif first_result:
                        self.consecutive_rejections += 1
                    self.current_state["status"] = "waiting" if waiting else "rejected"
                    set_warnings(self.current_state, all_warnings)
                    if total_value is not None:
                        # Unresolvable readings keep the last displayed total (dashboard
                        # would otherwise show "No data available" instead of the rejection).
                        self.current_state["total_value"] = total_value

                    if not waiting:
                        # Track last-rejected state (BL-14)
                        self.current_state["last_rejected_value"] = total_value
                        self.current_state["last_rejected_timestamp"] = datetime.now().strftime("%H:%M")
                        self.current_state["last_rejected_reasons"] = plausibility_warnings

                        shown = f"{total_value:.4f}" if total_value is not None else "unresolved"
                        logger.error(f"✗ Reading rejected: {shown} m³ (consecutive: {self.consecutive_rejections})")

                        # Check for stuck state
                        if self.consecutive_rejections >= self.max_consecutive_rejections:
                            prev_shown = f"{self.previous_value:.4f}" if self.previous_value is not None else "none"
                            stuck_msg = note(
                                f"STUCK: {self.consecutive_rejections} consecutive rejections. "
                                f"Previous value: {prev_shown}, Current: {shown}. "
                                f"If the previous value is wrong, enter the right one on the Config page.",
                                "rejected_in_a_row",
                                count=self.consecutive_rejections,
                            )
                            all_warnings.append(stuck_msg)
                            set_warnings(self.current_state, all_warnings)
                            logger.error(stuck_msg)

                    # Publish diagnostic state update so HA sees a rejection or a wait
                    # immediately (consecutive_rejections, last_rejected_*).
                    # Use the last accepted value for water_usage but still
                    # publish the raw inference result in water_usage_raw.
                    if self.previous_value is not None:
                        raw_total = self._compute_raw_total(raw_values)
                        await self.publish_to_mqtt(
                            self.previous_value,
                            all_warnings,
                            predictions,
                            leak_warning=self.leak_warning,
                            raw_value=raw_total,
                        )

                # 8. Save training images. The value is out already, and an error stays in there
                if self.training_images:
                    await asyncio.to_thread(self.training_images.save, self.config, predictions)

                logger.info("=" * 60)

            except UrlRefused as e:
                # Permanent until the address is changed: log it once, not on every cycle
                refusal = (camera_src, str(e))
                message = f"The camera address is not allowed: {e}"
                if refusal != self._camera_refusal:
                    logger.error(f"{message}. No readings until images.src is changed")
                self._camera_refusal = refusal
                self.current_state["status"] = "error"
                set_warnings(self.current_state, [message])
                self._set_failure("camera")
            except Exception as e:
                logger.error(f"Error during processing: {e}", exc_info=not isinstance(e, AnswerTooLarge))
                if not camera_answered:
                    self._camera_refusal = None  # allowed, but not reachable
                self.current_state["status"] = "error"
                set_warnings(self.current_state, [str(e)])
                if isinstance(e, BrokenImage):
                    self._set_failure("camera", str(e))
                elif camera_answered:
                    self._set_failure("internal", str(e))
                else:
                    self._set_failure("camera", str(e) if isinstance(e, (TimeoutError, AnswerTooLarge)) else None)
                # Note: this catch-all is for unexpected/generic errors only.
                # Structured statuses (`ok` / `alignment_failed` / `inference_failed`)
                # are recorded at their own dedicated branches above. Generic errors
                # are intentionally NOT counted in readings_total — adding them here
                # would inflate the metric with downstream/post-inference faults.
                # Try to save predictions if we got that far
                try:
                    if "predictions" in locals() and predictions:
                        self.current_state["predictions"] = [
                            {
                                "id": pred["id"],
                                "class": pred["class"],
                                "confidence": pred["confidence"],
                                "model": pred["model"],
                                "image_base64": base64.b64encode(pred["image_bytes"]).decode("utf-8"),
                            }
                            for pred in predictions.values()
                        ]
                except Exception as pred_err:
                    logger.error(f"Could not save predictions after error: {pred_err}")
            finally:
                self._last_processing_duration_s = round(time.monotonic() - t_start, 2)
                self.current_state["processing"] = False
                # Derive pipeline_status / is_live so the dashboard reflects the
                # latest health on every cycle (Issue #2). Idempotent.
                self._derive_pipeline_status()
                if self._recovery_due and self.current_state["pipeline_status"] == "OK":
                    self._recovery_due = False
                    self._notify_recovered()
                if self.state_store:
                    self.state_store.retry()  # also after a reading that was not accepted: there can be space again
                self.update_health()

        return self.current_state

    def get_metrics_snapshot(self) -> dict:
        """Public accessor for pipeline metrics snapshot (used by /api/metrics)."""
        return self._metrics.snapshot()

    def _get_active_model_name(self, model_type: str) -> Optional[str]:
        """Name of the model that reads, or of the method that reads the dials without one, or None."""
        reader = get_inference_service().reader(model_type)
        return reader.name if reader else None

    def _compute_raw_total(self, raw_values: Dict) -> Optional[float]:
        """Unrounded total from the continuous arrow predictions (computed by calculate_total)."""
        return raw_values.get("raw_total")

    async def publish_to_mqtt(
        self,
        value: float,
        warnings: List[str],
        predictions: Dict,
        *,
        leak_warning: bool = False,
        raw_value: Optional[float] = None,
    ) -> None:
        """Send the state with the published value, which follows the accepted ``value`` (see published_value.py).

        Without a ``raw_value`` the raw sensor gets the accepted value, also while a higher one is held.
        """
        published = self._state.published_value
        await self._mqtt.publish_to_mqtt(
            value if published is None else published,
            warnings,
            predictions,
            leak_warning=leak_warning,
            raw_value=value if raw_value is None else raw_value,
        )

    def _save_state(self) -> None:
        if self.state_store:
            self.state_store.save(
                self.previous_value,
                self.last_update_time,
                published_value=self._state.published_value,
                rate_history=self._rate_tracker.history,
                last_reset=self._state.last_reset,
            )

    def _init_published_value(self) -> None:
        """Load what Home Assistant has; old state files without it fall back to the accepted value."""
        published = self.state_store.load_published_value()
        self._state.first_after_reset = self._state.previous_value is None and published is not None
        self._state.published_value = self._state.previous_value if published is None else published
        self._state.last_reset = self.state_store.load_last_reset()

    async def reset_previous_value(self) -> None:
        """Reset the previous value (for a meter replacement). Waits for a running reading."""
        if self.processing_lock.locked():
            logger.info("The reset waits for the running reading")
        async with self.processing_lock:
            self._reset_previous_value()

    def _reset_previous_value(self) -> None:
        logger.info("Resetting previous value, rate history, and rejection counter")
        self.previous_value = None
        self.last_update_time = None
        self._state.reset_at = time.monotonic()
        # Home Assistant still has its value: the first new one decides whether this is another meter
        self._state.first_after_reset = self._state.published_value is not None
        self._mqtt.forget_state()
        self._rate_tracker.reset()
        self.consecutive_rejections = 0
        self._state.waiting_since = None
        self._reset_reanchor_candidates()
        self.leak_warning = False
        self.current_state["leak_warning"] = False
        # Status and warnings stay as they are for the API; the findings belonged to the value that is gone
        self.current_state["findings"] = [{"kind": "value_reset"}]

        # Clear last-published and last-rejected tracking (BL-14)
        self.current_state["last_published_value"] = None
        self.current_state["last_published_timestamp"] = None
        self.current_state["last_published_iso"] = None
        self.current_state["last_rejected_value"] = None
        self.current_state["last_rejected_timestamp"] = None
        self.current_state["last_rejected_reasons"] = []

        # Clear any pending confirmation (BL-07)
        self._cancel_confirmation_timer()
        self._pending_confirmation = None

        # Clear persisted state
        if self.state_store:
            self.state_store.forget_lost_value()
            self.state_store.clear()

        self.update_health()

    async def set_manual_value(self, value: float) -> bool:
        """Manually set the meter value (BL-15).

        Updates all internal state as if a reading was accepted, seeds rate
        history so the next automated reading doesn't trigger a false spike,
        and publishes the value to MQTT. Waits for a running reading, which would overwrite the value.

        Returns:
            True if value was published to MQTT, False otherwise
        """
        if self.processing_lock.locked():
            logger.info("The manual value waits for the running reading")
        async with self.processing_lock:
            return await self._set_manual_value(value)

    async def _set_manual_value(self, value: float) -> bool:
        logger.info(f"Manual meter set: {value:.4f} m³")

        # Update core state
        self.previous_value = value
        self._state.accepted_at = AcceptedAt.now()
        now = self._state.accepted_at.time

        # Clear and re-seed rate history
        self._rate_tracker.seed(value, now)

        # Reset plausibility tracking
        self.consecutive_rejections = 0
        self._state.waiting_since = None
        self._reset_reanchor_candidates()
        self.leak_warning = False
        self.current_state["leak_warning"] = False

        # Cancel any pending confirmation (BL-07)
        self._cancel_confirmation_timer()
        self._pending_confirmation = None

        # Persist state
        follow_accepted(self._state, value, self.config, by_hand=True)
        self._save_state()

        # Update current_state for UI
        self.current_state["total_value"] = value
        self.current_state["last_update"] = now.isoformat()
        self.current_state["status"] = "ok"
        set_warnings(self.current_state, [], extra=[{"kind": "manual_value", "value": value}])

        # Update last-published / clear last-rejected (BL-14)
        self.current_state["last_published_value"] = value
        self.current_state["last_published_timestamp"] = now.strftime("%H:%M")
        # Full ISO timestamp for age computation (Issue #2)
        self.current_state["last_published_iso"] = now.isoformat()
        self.current_state["last_rejected_value"] = None
        self.current_state["last_rejected_timestamp"] = None
        self.current_state["last_rejected_reasons"] = []

        self._set_failure(None)
        self.update_health()

        # Publish to MQTT via shared method (raw_value=value since no raw
        # predictions exist for a manual set). Without a connection it is sent after the next connect.
        can_publish = bool(self.ha_publish_enabled and self.mqtt_client and self.mqtt_client.is_connected())
        try:
            await self.publish_to_mqtt(
                value,
                [],
                {},
                leak_warning=False,
                raw_value=value,
            )
        except Exception as e:
            logger.error(f"Failed to publish manual value to MQTT: {e}")
            return False
        if can_publish:
            logger.info(f"Published manual value {value:.4f} to MQTT")
        return can_publish

    def toggle_ha_publish(self, enabled: bool) -> None:
        """Toggle Home Assistant MQTT publishing."""
        changed = enabled != self.ha_publish_enabled
        self.ha_publish_enabled = enabled
        self.current_state["ha_publish_enabled"] = enabled
        if changed and self.mqtt_client:
            # The Will is fixed at connect time. Stopping the old connection marks the entities unavailable.
            self.stop_mqtt()
            self.start_mqtt()
        logger.info(f"Home Assistant publishing {'enabled' if enabled else 'disabled'}")

    def publish_training_stats(self) -> None:
        """Publish training data statistics to HA via MQTT (slow cadence).

        Counts files in the training directories (unlabeled input and labeled
        ground truth) and publishes the counts to the ``training_stats`` topic
        so HA entities 7-10 receive updated values.
        """
        if not self.ha_publish_enabled:
            return
        if not self.mqtt_client or not self.mqtt_client.is_connected():
            return

        ha_config = self.config["homeassistant"]
        training_path = Path(self.config.get("low_confidence", {}).get("save_path", "/training"))

        digits_input = training_path / "digits" / "input"
        arrows_input = training_path / "arrows" / "input"
        digits_gt = training_path / "digits" / "ground_truth"
        arrows_gt = training_path / "arrows" / "ground_truth"

        payload = {
            "unlabeled_digits": (sum(1 for _ in digits_input.glob("*.jpg")) if digits_input.exists() else 0),
            "unlabeled_arrows": (sum(1 for _ in arrows_input.glob("*.jpg")) if arrows_input.exists() else 0),
            "training_digits": (
                sum(sum(1 for _ in d.glob("*.jpg")) for d in digits_gt.iterdir() if d.is_dir())
                if digits_gt.exists()
                else 0
            ),
            "training_arrows": (
                sum(sum(1 for _ in d.glob("*.jpg")) for d in arrows_gt.iterdir() if d.is_dir())
                if arrows_gt.exists()
                else 0
            ),
        }

        topic = ha_config["publish_topic"] + "/training_stats"
        self.mqtt_client.publish(topic, json.dumps(payload), qos=RETAINED_QOS, retain=True)
        logger.info(f"Published training stats to {topic}")

    async def _stats_loop(self) -> None:
        """Periodically publish training data stats to HA (every 5 minutes)."""
        return await self._scheduler._stats_loop()

    def start_stats_loop(self) -> None:
        """Start the periodic training stats background task."""
        return self._scheduler.start_stats_loop()

    def stop_stats_loop(self) -> None:
        """Cancel the periodic training stats background task."""
        return self._scheduler.stop_stats_loop()

    def start_health_loop(self) -> None:
        """Start the periodic health evaluation."""
        return self._scheduler.start_health_loop()

    def stop_health_loop(self) -> None:
        """Cancel the periodic health evaluation."""
        return self._scheduler.stop_health_loop()

    # ── MQTT delegation methods ─────────────────────────────────────────────

    def publish_discovery(self) -> None:
        """Delegate to MqttPublisher."""
        self._mqtt.publish_discovery()

    def start_mqtt(self):
        """Delegate to MqttPublisher."""
        self._mqtt.start()

    def _on_arrows_calibrated(self, config: dict) -> None:
        """A new arrow calibration was written: rebuild the backend when it is in use."""
        if config.get("inference", {}).get("arrows_mode") == "calibrated":
            get_inference_service().reload_models(config)

    async def _feed_calibration_session(self, whole_image: bytes, aligned: bool) -> None:
        """Hand the raw frame to the calibration collection; never lets it fail the reading."""
        try:
            await asyncio.get_running_loop().run_in_executor(
                None, self.calibration_session.on_frame, whole_image, aligned
            )
        except Exception as e:
            logger.warning(f"Calibration frame collection failed: {e}")

    @staticmethod
    def _model_settings(config: dict) -> tuple:
        """Settings that are read when the inference backends are built."""
        inference = config.get("inference", {}) or {}
        keys = ["device", "arrows_mode", "opencv_arrows", "calibrated_arrows"]
        keys += [f"{kind}_{name}" for kind in ("digits", "arrows") for name in ("model", "classes", "resolution")]
        return tuple(repr(inference.get(key)) for key in keys)

    def reload_config(self, new_config: dict) -> dict:
        """Hot-reload config into the running service.

        The only way a saved config gets into the service. Updates self.config and every part that uses it.
        MQTT, the models and the cyclic loop are restarted only if their own settings changed.

        Args:
            new_config: The new config dict (already validated).

        Returns:
            Dict with keys: config_updated (bool), mqtt_reconnected (bool), models_reloaded (bool).

        Raises:
            RecognitionHangs: Everything but the models is applied.
        """
        old_config = self.config
        old_mqtt = self.config.get("mqtt", {})
        new_mqtt = new_config.get("mqtt", {})

        # Check if MQTT connection params changed
        mqtt_changed = any(
            old_mqtt.get(k) != new_mqtt.get(k) for k in ("broker", "port", "username", "password", "client_id")
        )
        # The Will is fixed at connect time, so its topic and the publish switch need a new connection too.
        old_ha = old_config.get("homeassistant", {})
        new_ha = new_config.get("homeassistant", {})
        ha_enabled = new_ha.get("enabled", True)
        if ha_enabled == old_ha.get("enabled", True):
            ha_enabled = self.ha_publish_enabled  # the switch in the web UI stays until the setting changes
        mqtt_changed = (
            mqtt_changed
            or any(old_ha.get(k) != new_ha.get(k) for k in ("publish_topic", "device_id"))
            or ha_enabled != self.ha_publish_enabled
        )

        # Update main config
        self.config = new_config

        # Sync config to image pipeline
        self._image_pipeline.config = new_config

        # Re-sync cached scalars
        was_cyclic = self._cyclic_enabled()
        self.trigger_mode, self.cyclic_interval = trigger_settings(new_config)
        if self._cyclic_enabled() and not was_cyclic:
            self._state.ready_since = time.monotonic()  # nobody could expect a reading before
        self._rate_tracker.max_size = new_config.get("plausibility", {}).get("rate_history_size", 5)
        self.ha_publish_enabled = ha_enabled
        self.current_state["ha_publish_enabled"] = ha_enabled

        # Sync config to leak detector
        self._leak_detector.config = new_config

        # Sync config to plausibility checker
        self._plausibility_checker.config = new_config

        # Sync config to correction engine
        self._correction.config = new_config

        # Sync config to confirmation manager and MQTT publisher
        self._confirmation_manager.config = new_config
        self._mqtt.config = new_config

        models_changed = self._models_due or self._model_settings(old_config) != self._model_settings(new_config)
        self._models_due = models_changed

        # Reconnect MQTT if connection params changed
        if mqtt_changed and self.mqtt_client:
            logger.info("MQTT config changed — reconnecting")
            self.stop_mqtt()
            self.start_mqtt()

        # Changed trigger settings apply at once; a running reading goes on
        self._mqtt.update_subscriptions()
        self._scheduler.update_cyclic(self._cyclic_enabled(), self.cyclic_interval)

        # Last, because it fails if the recognition hangs
        try:
            if models_changed:
                logger.info("Model settings changed -- reloading inference backends")
                get_inference_service().reload_models(new_config)
                self._models_due = False
        finally:
            self.update_health()  # the thresholds may have changed
        logger.info("Config reloaded successfully")
        return {"config_updated": True, "mqtt_reconnected": mqtt_changed, "models_reloaded": models_changed}

    def stop_mqtt(self):
        """Delegate to MqttPublisher."""
        self._mqtt.stop()

    async def _cyclic_loop(self):
        """Periodically trigger process_reading at the configured interval."""
        return await self._scheduler._cyclic_loop()

    def start_cyclic_loop(self):
        """Follow the trigger settings from now on: run the cyclic loop while the mode asks for it."""
        return self._scheduler.start_cyclic(self._cyclic_enabled(), self.cyclic_interval)

    def _cyclic_enabled(self) -> bool:
        return self.trigger_mode in ("cyclic", "both")

    def stop_cyclic_loop(self):
        """Cancel the cyclic trigger background task."""
        return self._scheduler.stop_cyclic_loop()


# Global service instance
service: Optional[WatermeterService] = None


def get_service() -> WatermeterService:
    """Get or create the global service instance."""
    global service
    if service is None:
        service = WatermeterService()
    return service
