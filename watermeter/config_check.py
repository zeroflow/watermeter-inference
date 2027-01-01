"""Which settings of config.yaml the service can use (design D6 of flag-hidden-faults).

``check()`` turns a loaded config into one that the service can work with, and names what it could not use. A config that
works comes back with the same values. Judged is only what the code needs: numbers, lists, sections, and text where
something else fails. Limits, choices, switches and unknown keys of the schema are not judged, because such values work.
"""

import logging
import math
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

# Values for settings that the code reads without a default. They are those of the shipped config.yaml, except for the
# name: Home shows "Water meter" without one. Any other setting that is missing stays missing.
DEFAULTS: dict[str, Any] = {
    "images": {},
    "mqtt": {},
    "homeassistant.enabled": False,
    "homeassistant.discovery_prefix": "homeassistant",
    "homeassistant.publish_topic": "homeassistant/sensor/watermeter/state",
    "homeassistant.device.name": "Water meter",
    "homeassistant.device.manufacturer": "with Claude Code",
    "homeassistant.device.model": "OpenVINO Inference",
    "inference.confidence_threshold": 0.8,
    "inference.digits_model": (
        "/app/models/digits/model_digits_resnext50_32x4d_r128/model_digits_resnext50_32x4d_r128.xml"
    ),
    "inference.digits_classes": ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "NAN"],
    "inference.digits_resolution": 128,
    "inference.arrows_model": (
        "/app/models/arrows/model_arrows_efficientnetv2_rw_s_c10_r128_s8820/"
        "model_arrows_efficientnetv2_rw_s_c10_r128_s8820.xml"
    ),
    "inference.arrows_classes": ["0.0", "1.0", "2.0", "3.0", "4.0", "5.0", "6.0", "7.0", "8.0", "9.0"],
    "inference.arrows_resolution": 128,
    "plausibility.enable_reverse_detection": True,
    "plausibility.enable_rate_limit": True,
    "plausibility.max_rate_per_hour": 1.5,
    "plausibility.max_rate_per_reading": 0.15,
    "low_confidence.save_enabled": True,
    "low_confidence.save_path": "/training",
    "low_confidence.save_rate_limit": 3600,
    "persistence.state_file": "/data/state.json",
    "dashboard.host": "0.0.0.0",
    "dashboard.port": 8001,
    "logging.level": "INFO",
}
# Needed with images.process_separate
SEPARATE_IMAGES = {
    "images.digits": ["main_dig1", "main_dig2", "main_dig3"],
    "images.arrows": ["main_ana1", "main_ana2", "main_ana3", "main_ana4"],
}

# The code handles every value of these itself, or does not use them any more
NOT_JUDGED = {
    "detection.regions_to_check",
    "dashboard.auto_refresh_interval",
    "security.frame_ancestors",
    "inference.data_collection.quota_per_class",
    "inference.data_collection.dedup_threshold",
    "low_confidence.dedup_threshold",
}

# Text for which an empty value is the default. Elsewhere empty text has a meaning of its own, such as "no topic".
EMPTY_IS_DEFAULT = {
    "homeassistant.discovery_prefix",
    "homeassistant.publish_topic",
    "inference.digits_model",
    "inference.arrows_model",
    "inference.calibrated_arrows.calibration_file",
    "confirmation.request_topic",
    "low_confidence.save_path",
    "persistence.state_file",
    "alignment.archive_dir",
    "logging.level",
}
# An unquoted number fails in these, so it becomes text. Other text fields take it as it is.
MUST_BE_TEXT = EMPTY_IS_DEFAULT | {
    "images.src",
    "mqtt.trigger_topic",
    "mqtt.reset_topic",
    "confirmation.response_topic",
    "logging.format",
    "logging.file",
}

# Numbers for which a fraction fails
WHOLE = {
    "detection.digits.count",
    "detection.analogs.count",
    "mqtt.port",
    "mqtt.keepalive",
    "inference.digits_resolution",
    "inference.arrows_resolution",
    "plausibility.rate_history_size",
    "plausibility.sustained_rate_readings",
    "correction.top_k",
    "dashboard.port",
}
# Numbers for which infinity fails. Elsewhere it works as "no limit".
FINITE = WHOLE | {
    "images.fetch_delay",
    "alignment.min_inliers",
    "plausibility.reanchor_after",
    "confirmation.timeout_minutes",
}
# Outside of these the code fails. The limits of the schema are narrower, and values beyond them work.
RANGES: dict[str, tuple[float, float]] = {
    "detection.tilt_x": (-30, 30),
    "detection.tilt_y": (-30, 30),
    "detection.digits.count": (0, math.inf),
    "detection.analogs.count": (0, math.inf),
    "mqtt.port": (1, 65535),
    "mqtt.keepalive": (0, 65535),
    "inference.digits_resolution": (1, math.inf),
    "inference.arrows_resolution": (1, math.inf),
    "inference.calibrated_arrows.tip_percentile": (0, 100),
    "plausibility.rate_history_size": (0, math.inf),
    "plausibility.sustained_rate_readings": (1, math.inf),
    "correction.top_k": (1, math.inf),
    "dashboard.port": (0, 65535),
}
ABOVE_ZERO = {"images.timeout"}

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_REGION = "a list of regions, each with numbers for x, y, width and height, the last two above 0"
_UNUSABLE = object()


@dataclass(frozen=True)
class Unusable:
    """A setting whose value the service cannot use, and what is expected. Never the value: it can be a secret."""

    setting: str
    expected: str
    stops_readings: bool = False

    def __str__(self) -> str:
        return f"{self.setting} (expected: {self.expected})"

    @property
    def message(self) -> str:
        effect = "No reading starts until it is corrected" if self.stops_readings else "The default applies"
        return f"{self} cannot be used. {effect}."


def check(config: dict[str, Any], schema: dict[str, Any]) -> tuple[dict[str, Any], list[Unusable]]:
    """The config with which the service runs, and the settings that it cannot use. ``config`` is not changed.

    An empty or unusable setting is left out, so the default of the code applies, or gets the one in DEFAULTS.
    """
    unusable: list[Unusable] = []
    usable = _section(config, schema, "", unusable)
    defaults = dict(DEFAULTS)
    separate = bool(_at(usable, "images").get("process_separate"))
    if separate:
        defaults |= SEPARATE_IMAGES
    for setting, value in defaults.items():
        *parents, name = setting.split(".")
        node = usable
        for parent in parents:
            node = node.setdefault(parent, {})
        node.setdefault(name, value.copy() if isinstance(value, (dict, list)) else value)

    _check_log_format(usable, unusable)
    _check_markers(usable, unusable)
    _use_all_regions_without_a_count(config, usable)
    unusable = [replace(entry, stops_readings=_locates(entry.setting, separate)) for entry in unusable]
    if any(entry.stops_readings for entry in unusable):
        # No default can tell where the digits are. Without regions no reading starts, and Home and Home Assistant show a
        # problem. Reading on could give a wrong value, for example without the dials.
        detection = usable["detection"] = dict(_at(usable, "detection"))
        for kind in ("digits", "analogs"):
            detection[kind] = {k: v for k, v in _at(detection, kind).items() if k != "rois"}
    return usable, unusable


def _at(node: dict[str, Any], name: str) -> dict[str, Any]:
    section = node.get(name)
    return section if isinstance(section, dict) else {}


def _locates(setting: str, separate: bool) -> bool:
    """Whether a setting says where the digits and dials are."""
    return setting.split(".")[0] == "detection" or setting == "alignment" or separate and setting in SEPARATE_IMAGES


def _section(values: dict[str, Any], schema: dict[str, Any], path: str, unusable: list[Unusable]) -> dict[str, Any]:
    result = {}
    for key, value in values.items():
        part = schema["properties"].get(key)
        if part is None:  # unknown keys are kept
            result[key] = value
            continue
        setting = f"{path}{key}"
        kind = part.get("type")
        if setting in NOT_JUDGED or kind == "boolean":  # an empty switch is off, as it always was
            result[key] = value
        elif _is_empty(value, setting, part):
            continue
        elif kind == "object":
            if isinstance(value, dict):
                result[key] = _section(value, part, f"{setting}.", unusable)
            else:
                unusable.append(Unusable(setting, "a section with settings"))
        else:
            checked = _value(value, part, setting)
            if checked is _UNUSABLE:
                unusable.append(Unusable(setting, _expected(part, setting)))
            else:
                result[key] = checked
    return result


def _is_empty(value: Any, setting: str, part: dict[str, Any]) -> bool:
    """Whether a value counts as missing."""
    kind = part.get("type")
    if kind == "object":
        return not value  # also false, which works for some sections
    if setting == "images.timeout" and value is None:
        return False  # works as "no limit"
    if value is not None and not (isinstance(value, str) and not value.strip()):
        return False
    return kind in ("number", "integer", "array") or "enum" in part or setting in EMPTY_IS_DEFAULT


def _value(value: Any, part: dict[str, Any], setting: str) -> Any:
    """The value as the code needs it, or _UNUSABLE."""
    kind = part.get("type")
    if kind in ("number", "integer"):
        if setting == "images.timeout" and value is None:
            return value
        return _number(value, kind, setting)
    if kind == "array":
        if not isinstance(value, list):
            return _UNUSABLE
        if setting in SEPARATE_IMAGES:  # names of images, also unquoted numbers
            return _UNUSABLE if any(isinstance(name, (dict, list)) for name in value) else [str(n) for n in value]
        return value if setting == "detection.markers" else _items(value, part.get("items", {}))
    return _text(value, setting)


def _number(value: Any, kind: str, setting: str = "") -> Any:
    if isinstance(value, bool):  # counts as 1 or 0, for example "reanchor_after: false"
        return value
    if isinstance(value, str):
        try:
            number = float(value)
            value = int(number) if kind == "integer" and number.is_integer() else number
        except (ValueError, OverflowError):
            return _UNUSABLE
        if not math.isfinite(value):
            return _UNUSABLE
    if not isinstance(value, (int, float)) or math.isnan(value):
        return _UNUSABLE
    if math.isinf(value) and (setting in FINITE or setting.startswith("detection.")):
        return _UNUSABLE
    if setting in WHOLE and isinstance(value, float):
        if not value.is_integer():
            return _UNUSABLE
        value = int(value)
    low, high = RANGES.get(setting, (-math.inf, math.inf))
    if not low <= value <= high or setting in ABOVE_ZERO and value <= 0:
        return _UNUSABLE
    return value


def _items(values: list[Any], part: dict[str, Any]) -> Any:
    """A list of regions or of pairs with every number usable. Lists of text are not judged."""
    if part.get("type") == "object":
        return _all([_region(value) for value in values])
    if part.get("type") == "array":
        size = part["minItems"]
        return _all(
            [
                _all([_number(n, "number") for n in value])
                if isinstance(value, list) and len(value) == size
                else _UNUSABLE
                for value in values
            ]
        )
    return values


def _all(values: list[Any]) -> Any:
    return _UNUSABLE if any(value is _UNUSABLE for value in values) else values


def _region(value: Any) -> Any:
    if not isinstance(value, dict):
        return _UNUSABLE
    numbers = {name: _number(value.get(name), "number", "detection.") for name in ("x", "y", "width", "height")}
    if _all(list(numbers.values())) is _UNUSABLE or numbers["width"] <= 0 or numbers["height"] <= 0:
        return _UNUSABLE
    return {**value, **numbers}


def _text(value: Any, setting: str) -> Any:
    if setting == "logging.level":
        name = value.strip().upper() if isinstance(value, str) else None
        return name if name in logging.getLevelNamesMapping() else _UNUSABLE
    if isinstance(value, (dict, list, set)):
        return _UNUSABLE
    if isinstance(value, date):  # an unquoted date or time
        return str(value)
    if setting in MUST_BE_TEXT and not isinstance(value, str) and (value or setting in EMPTY_IS_DEFAULT):
        return _UNUSABLE if isinstance(value, bool) or not isinstance(value, (int, float)) else str(value)
    return value


def _expected(part: dict[str, Any], setting: str) -> str:
    kind = part.get("type")
    if setting == "logging.level":
        return f"one of {', '.join(LEVELS)}"
    if kind == "array":
        items = part.get("items", {}).get("type")
        return {"object": _REGION, "array": "a list of pairs of numbers"}.get(items, "a list")
    if kind not in ("number", "integer"):
        return "text"
    text = "a whole number" if setting in WHOLE else "a number"
    low, high = RANGES.get(setting, (-math.inf, math.inf))
    if high < math.inf:
        return f"{text} from {low} to {high}"
    if setting in ABOVE_ZERO:
        return f"{text} above 0"
    return f"{text}, at least {low}" if low > -math.inf else text


def _check_log_format(usable: dict[str, Any], unusable: list[Unusable]) -> None:
    """The format is only used with a log file, and then one without any field ends the start."""
    section = usable["logging"]
    if section.get("file") and section.get("format") is not None:
        try:
            logging.Formatter(section["format"])
        except ValueError:
            del section["format"]
            unusable.append(Unusable("logging.format", "a log format such as %(asctime)s %(message)s"))


def _check_markers(usable: dict[str, Any], unusable: list[Unusable]) -> None:
    """The markers are not needed with the alignment by features, so old ones do no harm there."""
    detection = _at(usable, "detection")
    if _at(usable, "alignment").get("method") != "features" and "markers" in detection:
        markers = _all([_region(value) for value in detection["markers"]])
        if markers is _UNUSABLE:
            del detection["markers"]
            unusable.append(Unusable("detection.markers", _REGION))
        else:
            detection["markers"] = markers


def _use_all_regions_without_a_count(config: dict[str, Any], usable: dict[str, Any]) -> None:
    """An empty count means all regions. The parts of the code differ in what a missing one means."""
    for kind in ("digits", "analogs"):
        section = _at(_at(usable, "detection"), kind)
        if "count" in _at(_at(config, "detection"), kind) and "count" not in section:
            section["count"] = len(section.get("rois", []))
