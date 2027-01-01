"""MQTT Publisher — Home Assistant integration for the watermeter service.

Encapsulates the HA entity registry, MQTT client lifecycle, and all
publish/callback methods that were previously on WatermeterService.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import paho.mqtt.client as mqtt

from . import mqtt_login
from .config_utils import has_broker, mask_url

logger = logging.getLogger(__name__)

DEFAULT_DEVICE_ID = "watermeter_ai"  # identity of every install without homeassistant.device_id
AVAILABLE = "online"
UNAVAILABLE = "offline"
HEALTH_EXPIRE_AFTER_S = 300  # the health message is repeated every minute
STOP_TIMEOUT_S = 2.0
RECONNECT_MIN_S = 5
RECONNECT_MAX_S = 120
# Retained messages use QoS 0. Paho repeats unacknowledged messages with a higher QoS after a reconnect, where an old
# one would overwrite the current state. Nothing is lost: all of them are sent again after every connect.
RETAINED_QOS = 0
# Empty until the first new meter cycle. Without the filter, Home Assistant logs a warning for each message.
LAST_RESET_TEMPLATE = "{{ value_json.last_reset | default('', true) }}"


# ---------------------------------------------------------------------------
# Home Assistant MQTT Discovery — Entity Registry
# ---------------------------------------------------------------------------
# Each dict describes one HA entity that belongs to the device (homeassistant.device_id).
# `publish_discovery()` iterates over this list to emit discovery messages.
#
# Keys:
#   object_id          – used in discovery topic and as the JSON payload key
#   name               – friendly name shown in HA
#   component          – "sensor" or "binary_sensor"
#   icon               – MDI icon string
#   device_class       – (optional) HA device class
#   state_class        – (optional) HA state class
#   last_reset_value_template – (optional) start of the meter cycle, only with state class "total"
#   unit_of_measurement – (optional)
#   entity_category    – (optional) "diagnostic" (HA rejects "config" on read-only sensors)
#   state_topic_key    – "main" (default), "training_stats", "health" or "availability"
#   attributes         – (optional) health fields shown as attributes ("health" topic only)
#   expire_after       – (optional) seconds without a message until HA marks it unavailable
#   options            – (optional) list of enum options (for enum sensors)
# ---------------------------------------------------------------------------
_HA_ENTITIES = [
    # ── Primary entities (published every reading) ─────────────────────────
    {
        "object_id": "water_usage",
        "name": "Water Usage",
        "component": "sensor",
        "icon": "mdi:water",
        "device_class": "water",
        "state_class": "total",
        "last_reset_value_template": LAST_RESET_TEMPLATE,
        "unit_of_measurement": "m\u00b3",
    },
    {
        "object_id": "water_usage_raw",
        "name": "Water Usage Raw",
        "component": "sensor",
        "icon": "mdi:water-outline",
        "device_class": "water",
        "state_class": "total",
        "last_reset_value_template": LAST_RESET_TEMPLATE,
        "unit_of_measurement": "m\u00b3",
    },
    {
        "object_id": "leak_warning",
        "name": "Leak Warning",
        "component": "binary_sensor",
        "icon": "mdi:water-alert",
        "device_class": "moisture",
    },
    {
        "object_id": "problem",
        "name": "Problem",
        "component": "binary_sensor",
        "device_class": "problem",
        "state_topic_key": "health",
        "attributes": ["reason", "message", "last_good_reading"],
        "expire_after": HEALTH_EXPIRE_AFTER_S,
    },
    {
        "object_id": "last_good_reading",
        "name": "Last Good Reading",
        "component": "sensor",
        "icon": "mdi:clock-check-outline",
        "device_class": "timestamp",
        "entity_category": "diagnostic",
        "state_topic_key": "health",
    },
    # ── Diagnostic entities ────────────────────────────────────────────────
    {
        "object_id": "min_confidence",
        "name": "Minimum Confidence",
        "component": "sensor",
        "icon": "mdi:percent-circle",
        "state_class": "measurement",
        "unit_of_measurement": "%",
        "entity_category": "diagnostic",
    },
    {
        "object_id": "status",
        "name": "Status",
        "component": "sensor",
        "icon": "mdi:information-outline",
        "entity_category": "diagnostic",
        "device_class": "enum",
        "state_topic_key": "health",  # the main topic is silent while no image can be read
        "options": [
            "idle",
            "ok",
            "warning",
            "error",
            "no_models",
            "pending_confirmation",
            "processing",
            "timeout",
            "rejected",
            "waiting",
            "alignment_failed",
            "inference_failed",
        ],
    },
    {
        "object_id": "consecutive_rejections",
        "name": "Consecutive Rejections",
        "component": "sensor",
        "icon": "mdi:close-octagon-outline",
        "state_class": "measurement",
        "entity_category": "diagnostic",
    },
    {
        "object_id": "pipeline_status",
        "name": "Pipeline Status",
        "component": "sensor",
        "icon": "mdi:pipe-valve",
        "device_class": "enum",
        "options": ["OK", "DEGRADED", "REJECTED", "FAILED", "STALE"],
        "entity_category": "diagnostic",
        "state_topic_key": "health",
        "attributes": ["last_error"],
    },
    {
        "object_id": "consecutive_alignment_failures",
        "name": "Consecutive Alignment Failures",
        "component": "sensor",
        "icon": "mdi:image-broken-variant",
        "state_class": "measurement",
        "entity_category": "diagnostic",
        "state_topic_key": "health",
    },
    {
        "object_id": "unlabeled_digits",
        "name": "Unlabeled Images (Digits)",
        "component": "sensor",
        "icon": "mdi:image-edit-outline",
        "state_class": "measurement",
        "unit_of_measurement": "images",
        "entity_category": "diagnostic",
        "state_topic_key": "training_stats",
    },
    {
        "object_id": "unlabeled_arrows",
        "name": "Unlabeled Images (Arrows)",
        "component": "sensor",
        "icon": "mdi:image-edit-outline",
        "state_class": "measurement",
        "unit_of_measurement": "images",
        "entity_category": "diagnostic",
        "state_topic_key": "training_stats",
    },
    {
        "object_id": "training_digits",
        "name": "Training Images (Digits)",
        "component": "sensor",
        "icon": "mdi:image-check",
        "state_class": "total_increasing",
        "unit_of_measurement": "images",
        "entity_category": "diagnostic",
        "state_topic_key": "training_stats",
    },
    {
        "object_id": "training_arrows",
        "name": "Training Images (Arrows)",
        "component": "sensor",
        "icon": "mdi:image-check",
        "state_class": "total_increasing",
        "unit_of_measurement": "images",
        "entity_category": "diagnostic",
        "state_topic_key": "training_stats",
    },
    {
        "object_id": "last_rejected_value",
        "name": "Last Rejected Value",
        "component": "sensor",
        "icon": "mdi:water-remove",
        "device_class": "water",
        "unit_of_measurement": "m\u00b3",
        "entity_category": "diagnostic",
    },
    {
        "object_id": "last_rejected_reason",
        "name": "Last Rejected Reason",
        "component": "sensor",
        "icon": "mdi:alert-circle-outline",
        "entity_category": "diagnostic",
    },
    {
        "object_id": "average_rate",
        "name": "Average Rate",
        "component": "sensor",
        "icon": "mdi:speedometer",
        "state_class": "measurement",
        "unit_of_measurement": "m\u00b3/h",
        "entity_category": "diagnostic",
    },
    {
        "object_id": "last_update",
        "name": "Last Update",
        "component": "sensor",
        "icon": "mdi:clock-outline",
        "device_class": "timestamp",
        "entity_category": "diagnostic",
    },
    {
        "object_id": "mqtt_connected",
        "name": "MQTT Connected",
        "component": "binary_sensor",
        "device_class": "connectivity",
        "entity_category": "diagnostic",
        "state_topic_key": "availability",
    },
    {
        "object_id": "processing",
        "name": "Processing",
        "component": "binary_sensor",
        "device_class": "running",
        "entity_category": "diagnostic",
    },
    # ── Timing entities ────────────────────────────────────────────────────
    {
        "object_id": "inference_duration",
        "name": "Inference Duration",
        "component": "sensor",
        "icon": "mdi:timer-outline",
        "device_class": "duration",
        "state_class": "measurement",
        "unit_of_measurement": "ms",
        "entity_category": "diagnostic",
    },
    {
        "object_id": "processing_duration",
        "name": "Processing Duration",
        "component": "sensor",
        "icon": "mdi:timer",
        "device_class": "duration",
        "state_class": "measurement",
        "unit_of_measurement": "s",
        "entity_category": "diagnostic",
    },
    # ── Model entities ─────────────────────────────────────────────────────
    {
        "object_id": "active_digits_model",
        "name": "Active Digits Model",
        "component": "sensor",
        "icon": "mdi:brain",
        "entity_category": "diagnostic",
    },
    {
        "object_id": "active_arrows_model",
        "name": "Active Arrows Model",
        "component": "sensor",
        "icon": "mdi:brain",
        "entity_category": "diagnostic",
    },
]


def wanted_subscriptions(mqtt_config: dict, trigger_mode: str, confirmation: dict) -> Dict[str, int]:
    """Topics and their QoS that a configuration needs."""
    topics = {mqtt_config.get("reset_topic"): 2, "homeassistant/status": 1}
    if trigger_mode in ("mqtt", "both"):
        topics[mqtt_config.get("trigger_topic")] = 2
    if confirmation["enabled"]:
        topics[confirmation["response_topic"]] = 2
    return {topic: qos for topic, qos in topics.items() if topic}


class MqttPublisher:
    """Manages the paho MQTT client, HA discovery, and all publish/callback logic.

    Args:
        config: The full service config dict.
        meter_state: MeterState instance (reads previous_value, current_state, etc.)
        rate_tracker: RateTracker instance for average_rate_per_hour.
        confirmation_manager: ConfirmationManager instance for get_config() / handle_response().
        on_trigger: Callback invoked when a trigger MQTT message arrives.
            Coroutine function without arguments (process_reading of the service).
        on_reset: Callback invoked when a reset MQTT message arrives.
            Coroutine function without arguments (reset_previous_value of the service).
        get_active_model_fn: Optional callable(model_type: str) -> Optional[str].
        get_inference_duration_fn: Optional callable() -> Optional[int].
        get_processing_duration_fn: Optional callable() -> Optional[float].
        publish_fn: Optional coroutine function used for confirmation replies, normally the
            service's ``publish_to_mqtt``, which sends the published value. Falls back
            to this publisher's ``publish_to_mqtt``, which sends the value as it is.
        get_health_fn: Optional callable() -> HealthResult, used on connect.
    """

    def __init__(
        self,
        config: dict,
        meter_state,
        rate_tracker,
        confirmation_manager,
        on_trigger: Callable,
        on_reset: Callable,
        get_active_model_fn: Optional[Callable] = None,
        get_inference_duration_fn: Optional[Callable] = None,
        get_processing_duration_fn: Optional[Callable] = None,
        publish_fn: Optional[Callable] = None,
        get_health_fn: Optional[Callable] = None,
    ) -> None:
        self.config = config
        self._meter_state = meter_state
        self._rate_tracker = rate_tracker
        self._confirmation_manager = confirmation_manager
        self._on_trigger = on_trigger
        self._on_reset = on_reset
        self._get_active_model_fn = get_active_model_fn
        self._get_inference_duration_fn = get_inference_duration_fn
        self._get_processing_duration_fn = get_processing_duration_fn
        self._publish_fn = publish_fn
        self._get_health_fn = get_health_fn

        self.mqtt_client = None
        self.loop = None
        self._subscriptions: Dict[str, int] = {}  # topic -> QoS on the current connection
        self._subscription_lock = threading.Lock()  # on_connect runs in paho's thread, config changes do not
        self._last_status: Optional[str] = None  # result of the last finished reading, for the health message
        self._last_state: Optional[Dict] = None  # last state message, also if it could not be sent
        # Availability topic of the current connection. None while publishing is off: such an instance must not
        # mark a publishing instance with the same topics as offline.
        self._availability_topic: Optional[str] = None
        # Why there is no connection, in words for the web UI; None while connected or before the first answer
        self.connection_problem: Optional[str] = None
        self._logged_in = False
        self._refused = False  # the disconnect that follows a refusal is no news

    # ── State accessors ─────────────────────────────────────────────────────

    @property
    def trigger_mode(self) -> str:
        """Trigger mode from config."""
        return self.config.get("trigger", {}).get("mode", "mqtt")

    # ── Publish methods ─────────────────────────────────────────────────────

    async def publish_to_mqtt(
        self,
        value: float,
        warnings: List[str],
        predictions: Dict,
        *,
        leak_warning: bool = False,
        raw_value: Optional[float] = None,
    ) -> None:
        """Publish a full-state JSON payload to the shared HA state topic.

        Without a connection the payload is kept and sent after the next connect.
        """
        # Minimum confidence across all predictions (percent)
        if predictions:
            min_conf = min(p["confidence"] for p in predictions.values()) * 100
            min_conf = round(min_conf, 1)
        else:
            min_conf = None

        # Average consumption rate
        avg_rate = self._rate_tracker.average_rate_per_hour

        # Last rejected reason — may be a list; join if so
        rejected_reasons = self._meter_state.current_state.get("last_rejected_reasons") or []
        if isinstance(rejected_reasons, list):
            last_rejected_reason = "; ".join(rejected_reasons) if rejected_reasons else ""
        else:
            last_rejected_reason = str(rejected_reasons)

        # Timing / model info via optional callbacks
        inference_dur = self._get_inference_duration_fn() if self._get_inference_duration_fn else None
        processing_dur = self._get_processing_duration_fn() if self._get_processing_duration_fn else None
        digits_model = self._get_active_model_fn("digits") if self._get_active_model_fn else None
        arrows_model = self._get_active_model_fn("arrows") if self._get_active_model_fn else None

        self._last_state = {
            "water_usage": round(value, 4),
            "water_usage_raw": round(raw_value, 6) if raw_value is not None else round(value, 4),
            "leak_warning": leak_warning,
            "min_confidence": min_conf,
            "status": self._meter_state.current_state.get("status", "idle"),
            "consecutive_rejections": self._meter_state.consecutive_rejections,
            "last_rejected_value": self._meter_state.current_state.get("last_rejected_value"),
            "last_rejected_reason": last_rejected_reason,
            "average_rate": round(avg_rate, 4) if avg_rate is not None else None,
            "last_update": datetime.now().astimezone().isoformat(),
            "processing": False,
            "confirmation_pending": self._confirmation_manager._pending_confirmation is not None,
            "inference_duration": inference_dur,
            "processing_duration": processing_dur,
            "active_digits_model": digits_model,
            "active_arrows_model": arrows_model,
            # Pipeline-health fields (Task 4): keep dashboard + HA in lockstep.
            "pipeline_status": self._meter_state.current_state.get("pipeline_status", "OK"),
            "consecutive_alignment_failures": self._meter_state.current_state.get("consecutive_alignment_failures", 0),
            "last_alignment_error": self._meter_state.current_state.get("last_alignment_error"),
        }

        if self._meter_state.last_reset:
            self._last_state["last_reset"] = self._meter_state.last_reset

        if not self._meter_state.ha_publish_enabled:
            logger.info("HA publishing disabled - skipping MQTT publish")
        elif not self.mqtt_client or not self.mqtt_client.is_connected():
            logger.warning("MQTT client not connected - the state is sent after the next connect")
        else:
            self._send_last_state()

    def _send_last_state(self) -> None:
        if self._last_state is None or not self._meter_state.ha_publish_enabled:
            return
        topic = self.config["homeassistant"]["publish_topic"]
        self.mqtt_client.publish(topic, json.dumps(self._last_state), qos=RETAINED_QOS, retain=True)
        logger.info(f"Published to MQTT: {topic}")

    def forget_state(self) -> None:
        """After a reset the last state is no longer sent on a new connection."""
        self._last_state = None

    def publish_health(self, health) -> None:
        """Publish the health result and repeat the availability (both retained)."""
        if not self._meter_state.ha_publish_enabled or not self._availability_topic:
            return
        if not self.mqtt_client or not self.mqtt_client.is_connected():
            return

        state = self._meter_state.current_state
        stage = state.get("failure_stage")
        status = state.get("status", "idle")
        if status == "processing":  # the timer fell into a reading: the result of the last one still stands
            status = self._last_status or status
        self._last_status = status
        payload = {
            **health.as_dict(),
            "status": status,
            "consecutive_alignment_failures": state.get("consecutive_alignment_failures", 0),
            "pipeline_status": state.get("pipeline_status", "OK"),
            "last_error": (state.get("failure_detail") or stage) if stage else None,
        }
        topic = self.config["homeassistant"]["publish_topic"] + "/health"
        self.mqtt_client.publish(topic, json.dumps(payload), qos=RETAINED_QOS, retain=True)
        # Last, so entities become available only after their state is there.
        self.mqtt_client.publish(self._availability_topic, AVAILABLE, qos=RETAINED_QOS, retain=True)

    def _publish_current_health(self) -> None:
        if self._get_health_fn is not None:
            self.publish_health(self._get_health_fn())

    def _publish_everything(self) -> None:
        """Entities first, then their state and health, then "online" (with the health), then the training stats."""
        if not self.mqtt_client or not self.mqtt_client.is_connected():
            return
        for publish in (
            self.publish_discovery,
            self._send_last_state,
            self._publish_current_health,
            self.publish_training_stats,
            self._send_confirmation_request,
        ):
            try:
                publish()
            except Exception as e:
                logger.error(f"Publishing after the connect failed in {publish.__name__}: {e!r}")

    def _send_confirmation_request(self) -> None:
        self._confirmation_manager.send_unsent_request(self.mqtt_client)

    def _on_event_loop(self, function: Callable[[], None]) -> None:
        """Run it where the readings publish too, so an older state cannot overtake a newer one."""
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(function)
        else:
            function()

    def publish_training_stats(self) -> None:
        """Publish training data statistics to HA via MQTT (slow cadence)."""
        if not self._meter_state.ha_publish_enabled:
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

    def publish_discovery(self) -> None:
        """Publish Home Assistant MQTT Discovery messages for all entities."""
        if not self.mqtt_client or not self.mqtt_client.is_connected():
            logger.warning("MQTT client not connected - skipping discovery")
            return

        if not self._meter_state.ha_publish_enabled:
            logger.warning("Home Assistant publishing not enabled - skipping discovery")
            return

        ha_config = self.config["homeassistant"]
        discovery_prefix = ha_config["discovery_prefix"]
        main_state_topic = ha_config["publish_topic"]
        availability_topic = f"{main_state_topic}/availability"
        state_topics = {
            "main": main_state_topic,
            "training_stats": f"{main_state_topic}/training_stats",
            "health": f"{main_state_topic}/health",
            "availability": availability_topic,
        }
        device_id = ha_config.get("device_id") or DEFAULT_DEVICE_ID

        # Shared device block — identical in every discovery message
        device_block = {
            "identifiers": [device_id],
            "name": ha_config["device"]["name"],
            "manufacturer": ha_config["device"]["manufacturer"],
            "model": ha_config["device"]["model"],
        }

        for entity in _HA_ENTITIES:
            component = entity["component"]
            object_id = entity["object_id"]

            topic_key = entity.get("state_topic_key", "main")

            # Build discovery payload
            payload: Dict = {
                "name": entity["name"],
                "unique_id": f"{device_id}_{object_id}",
                "state_topic": state_topics[topic_key],
                "value_template": "{{ value_json." + object_id + " }}",
                "device": device_block,
            }

            # Optional fields
            for key in (
                "device_class",
                "state_class",
                "last_reset_value_template",
                "unit_of_measurement",
                "icon",
                "entity_category",
                "options",
                "expire_after",
            ):
                if key in entity:
                    payload[key] = entity[key]
            if "attributes" in entity:
                fields = ", ".join(f"'{name}': value_json.{name}" for name in entity["attributes"])
                payload["json_attributes_topic"] = state_topics[topic_key]
                payload["json_attributes_template"] = "{{ {" + fields + "} | tojson }}"

            # Binary sensor specifics
            if component == "binary_sensor":
                payload["payload_on"] = True
                payload["payload_off"] = False

            if topic_key == "availability":
                # The connection sensor shows "disconnected" instead of becoming unavailable.
                del payload["value_template"]
                payload["payload_on"] = AVAILABLE
                payload["payload_off"] = UNAVAILABLE
            else:
                payload["availability_topic"] = availability_topic
                payload["payload_available"] = AVAILABLE
                payload["payload_not_available"] = UNAVAILABLE

            # Discovery topic: {prefix}/{component}/{device_id}/{object_id}/config
            discovery_topic = f"{discovery_prefix}/{component}/{device_id}/{object_id}/config"
            self.mqtt_client.publish(discovery_topic, json.dumps(payload), qos=RETAINED_QOS, retain=True)

        logger.info(f"Published MQTT Discovery for {len(_HA_ENTITIES)} entities")

    # ── MQTT Callbacks ──────────────────────────────────────────────────────

    def on_connect(self, client, userdata, connect_flags, reason_code, properties):
        """MQTT connect callback (paho v2 API)."""
        if reason_code == 0:
            logger.info("Connected to MQTT broker")
            self._logged_in, self._refused, self.connection_problem = True, False, None
            with self._subscription_lock:
                self._subscriptions = wanted_subscriptions(
                    self.config["mqtt"], self.trigger_mode, self._confirmation_manager.get_config()
                )
                for topic, qos in self._subscriptions.items():
                    client.subscribe(topic, qos=qos)
                    logger.info(f"Subscribed to {topic}")
            self._on_event_loop(self._publish_everything)
        else:
            self._refused = True
            self.connection_problem = mqtt_login.refusal(
                getattr(reason_code, "value", reason_code), client.username is not None
            )
            logger.error(f"The MQTT broker refused the login: {reason_code}. Trying again with growing pauses")

    def update_subscriptions(self) -> None:
        """Follow changed topics and trigger modes on the current connection. A later connection does it by itself."""
        client = self.mqtt_client
        if not client or not client.is_connected():
            return
        try:
            wanted = wanted_subscriptions(
                self.config["mqtt"], self.trigger_mode, self._confirmation_manager.get_config()
            )
            with self._subscription_lock:
                current, self._subscriptions = self._subscriptions, wanted
                for topic in current.keys() - wanted.keys():
                    client.unsubscribe(topic)
                    logger.info(f"Unsubscribed from {topic}")
                for topic in wanted.keys() - current.keys():
                    client.subscribe(topic, qos=wanted[topic])
                    logger.info(f"Subscribed to {topic}")
        except Exception as e:
            logger.error(f"Could not change the MQTT subscriptions: {e!r}")

    def on_connect_fail(self, client, userdata):
        """No connection to the broker. Paho calls this while it handles the error and then tries again by itself."""
        error = sys.exc_info()[1]
        self.connection_problem = mqtt_login.unreachable(error)
        logger.warning(f"MQTT broker not reachable ({error}). Trying again")

    def on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        """MQTT disconnect callback (paho v2 API). Paho reconnects by itself."""
        if reason_code == 0:
            logger.info("Disconnected from MQTT broker (clean)")
        else:
            logger.warning(f"Disconnected from MQTT broker: {reason_code}")
            if not self._refused:
                self.connection_problem = mqtt_login.LOST if self._logged_in else mqtt_login.NOT_A_BROKER
        self._logged_in = self._refused = False

    def on_message(self, client, userdata, msg):
        """MQTT message callback."""
        mqtt_config = self.config["mqtt"]
        topic = msg.topic
        payload = msg.payload.decode("utf-8")

        logger.info(f"MQTT message: {topic} = {payload}")

        if topic == mqtt_config.get("trigger_topic"):
            if payload == mqtt_config.get("trigger_payload"):
                logger.info("Trigger received - starting processing")
                # Start processing in background from MQTT thread
                if self.loop:
                    asyncio.run_coroutine_threadsafe(self._on_trigger(), self.loop)
                else:
                    logger.error("Event loop not available - cannot process reading")

        elif topic == mqtt_config.get("reset_topic"):
            # On the event loop, where the reset waits for a running reading
            if self.loop:
                asyncio.run_coroutine_threadsafe(self._on_reset(), self.loop)
            else:
                logger.error("Event loop not available - cannot reset")

        elif topic == self._confirmation_manager.get_config()["response_topic"]:
            # Replies publish through the service wrapper so a held value stays held.
            publish_fn = self._publish_fn or self.publish_to_mqtt
            # Route through event loop to keep state mutations on the main thread
            if self.loop:
                self.loop.call_soon_threadsafe(
                    self._confirmation_manager.handle_response,
                    payload,
                    self.loop,
                    publish_fn,
                )
            else:
                self._confirmation_manager.handle_response(
                    payload,
                    loop=self.loop,
                    publish_fn=publish_fn,
                )

        elif topic == "homeassistant/status":
            if payload == "online":
                logger.info("Home Assistant came online - republishing discovery")
                self._on_event_loop(self._publish_everything)

    # ── Client lifecycle ────────────────────────────────────────────────────

    def start(self) -> None:
        """Initialize and start the MQTT client. Does not wait for the broker.

        Paho's thread makes the first connection and all later ones, one attempt at a time.
        """
        # Capture the event loop for MQTT callbacks
        try:
            self.loop = asyncio.get_running_loop()
            logger.info("Event loop captured for MQTT callbacks")
        except RuntimeError:
            logger.warning("No running event loop - MQTT triggers may not work")

        mqtt_config = self.config.get("mqtt") or {}
        self._logged_in, self._refused, self.connection_problem = False, False, None

        # Exists without a usable broker too: a reload replaces it once a broker is saved
        self.mqtt_client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=str(mqtt_config.get("client_id") or ""),
        )
        if not has_broker(mqtt_config):
            self.connection_problem = "No MQTT broker is set."
            logger.warning("No MQTT broker is configured. MQTT starts when one is saved")
            return

        # MQTT authentication: env vars override config
        username = os.environ.get("MQTT_USERNAME") or mqtt_config.get("username")
        password = os.environ.get("MQTT_PASSWORD") or mqtt_config.get("password")
        if username:
            try:
                # An unquoted number in config.yaml is not a string
                self.mqtt_client.username_pw_set(str(username), None if password is None else str(password))
            except ValueError:  # not logged: its text can quote the login
                self.connection_problem = "The user name or the password contains invalid characters."
                logger.error("The MQTT username or password contains invalid characters. No MQTT until it is changed")
                return
            logger.info("MQTT authentication configured")

        # Must be set before the connection. The broker sends it when the connection ends without a disconnect.
        self._availability_topic = None
        publish_topic = self.config.get("homeassistant", {}).get("publish_topic")
        if self._meter_state.ha_publish_enabled and publish_topic:
            self._availability_topic = f"{publish_topic}/availability"
            self.mqtt_client.will_set(self._availability_topic, UNAVAILABLE, qos=1, retain=True)

        self.mqtt_client.on_connect = self._guarded(self.on_connect)
        self.mqtt_client.on_connect_fail = self._guarded(self.on_connect_fail)
        self.mqtt_client.on_message = self._guarded(self.on_message)
        self.mqtt_client.on_disconnect = self._guarded(self.on_disconnect)
        self.mqtt_client.on_socket_open = self._close_if_stopped
        self.mqtt_client.reconnect_delay_set(min_delay=RECONNECT_MIN_S, max_delay=RECONNECT_MAX_S)

        broker, port = mqtt_config["broker"], mqtt_config.get("port", 1883)
        logger.info(f"Connecting to MQTT broker {mask_url(broker)}:{port}")  # somebody may enter a URL with a login
        try:
            # Paho's thread would end without a message on these
            str(broker).encode("idna")
            if not 0 < port < 65536:
                raise ValueError("Invalid port number.")
            self.mqtt_client.connect_async(broker, port, mqtt_config.get("keepalive", 60))
        except (TypeError, ValueError) as e:
            self.connection_problem = "The address or the port of the broker cannot be used."
            logger.error(f"The address of the MQTT broker cannot be used ({e}). No MQTT until it is changed")
            return
        self.mqtt_client.loop_start()
        logger.info("MQTT client started")

    def _guarded(self, callback: Callable) -> Callable:
        """An exception in a callback would end paho's thread, and with it the connection, for good."""

        def run(client, *args):
            if client is not self.mqtt_client:  # stopped or replaced
                return
            try:
                callback(client, *args)
            except Exception as e:
                logger.error(f"MQTT callback {callback.__name__} failed: {e!r}")

        return run

    def _close_if_stopped(self, client, userdata, sock) -> None:
        """A connection attempt can outlast stop(). Its client id may be in use again, so it must not log in."""
        if client is not self.mqtt_client:
            sock.close()

    def stop(self) -> None:
        """Mark the entities unavailable and stop the MQTT client.

        The broker does not send the Will on a clean disconnect, so "offline" is published explicitly. Works on the
        topic of the current connection, because the config may already hold a new one.
        """
        client = self.mqtt_client
        if not client:
            return
        topic, self._availability_topic = self._availability_topic, None
        if topic and client.is_connected():
            try:
                client.publish(topic, UNAVAILABLE, qos=1, retain=True).wait_for_publish(STOP_TIMEOUT_S)
            except (RuntimeError, ValueError) as e:
                logger.warning(f"Could not mark the entities unavailable: {e}")
        self.mqtt_client = None  # from here on the old client opens no connection, see _close_if_stopped
        client.disconnect()
        # loop_stop() waits for a running name lookup or connection attempt
        stopper = threading.Thread(target=self._stop_thread, args=(client,), daemon=True)
        stopper.start()
        stopper.join(STOP_TIMEOUT_S)
        logger.info("MQTT client stopped")

    @staticmethod
    def _stop_thread(client) -> None:
        try:
            client.loop_stop()
        except AttributeError:  # paho 2.1: its thread ended between the check and the join
            pass
