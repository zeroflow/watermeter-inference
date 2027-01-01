"""Decides whether the displayed meter reading can be trusted, and why not.

One pure function for all outputs, so Home Assistant, the dashboard and the status API never disagree. It takes no
lock and does no I/O: the health timer must get an answer while a reading hangs.
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from .dial_fit import RUN, Contradiction

MIN_READING_AGE_S = 30 * 60  # cyclic: at least this long, however short the interval is
TRIGGERED_READING_AGE_S = 12 * 60 * 60  # only the sender knows when the next trigger is due
DEFAULT_MAX_REJECTIONS = 10  # above plausibility.reanchor_after (6): a gap that heals itself raises no alarm
STARTUP_GRACE_S = 5 * 60  # every start triggers a reading at once

FAILURE_TEXTS = {
    "camera": (
        "The camera did not deliver an image",
        "Check that the camera is switched on and that its address in the configuration is correct.",
    ),
    "alignment": (
        "The camera image could not be aligned",
        "Check that the camera has not moved, the lens is clean and the light works.",
    ),
    "recognition": (
        "The digits and dials could not be recognized",
        "Check the active models on the Training page.",
    ),
    "recognition_hangs": (
        "The recognition has not answered for 2 minutes",
        "The app ends by itself if the recognition has worked before, and the restart policy of the container starts "
        "it again. If this message stays, restart the container, then the host: a driver can hang.",
    ),
    "internal": ("The reading failed with an unexpected error", "Check the container log."),
}

# The way out when entering the value does not help
MISREAD = (
    "If a digit is clear but the value beneath its image is wrong, the recognition misreads it: "
    "select the image to send it to labelling, then train a model and activate it."
)

_NEW_REFERENCE = (
    "Take a new reference image on the ROI page, then check that all regions still fit. "
    "To read without alignment, set alignment.method: template and remove the markers in the configuration."
)
_CAMERA_VIEW = (
    "Check that the camera has not moved, the lens is clean and the light works. "
    "After an intended move, take a new reference image on the ROI page and set the regions again."
)
_MARKERS = (
    "Save the markers again on the ROI page. If the reference image is missing too, take a new one first and check "
    "that all regions still fit."
)

# Error reason of the alignment: what is wrong (completes "could not be aligned: ...") and what to do
ALIGNMENT_TEXTS = {
    "impossible_tilt": (
        "the saved tilt does not work with the saved lens correction",
        "Use less tilt or another lens correction in the step Lens and rotation of the ROI page. In the configuration "
        "these are detection.tilt_x, detection.tilt_y and detection.fisheye_correction.",
    ),
    "reference_missing": ("the reference image is missing", _NEW_REFERENCE),
    "reference_unusable": ("the reference image is damaged or shows too little detail", _NEW_REFERENCE),
    "insufficient_matches": ("it has too little in common with the reference image", _CAMERA_VIEW),
    "low_inliers": ("it does not match the reference image well enough", _CAMERA_VIEW),
    "transform_failed": ("no position was found at which it fits", _CAMERA_VIEW),
    "implausible_transform": ("the view differs too much from the reference image", _CAMERA_VIEW),
    "high_reprojection_error": ("it does not match the reference image exactly enough", _CAMERA_VIEW),
    "low_confidence": ("a marker was not found", _CAMERA_VIEW),
    "insufficient_markers": ("fewer than two markers are set", _MARKERS),
    "templates_missing": ("the saved images of the markers are missing or damaged", _MARKERS),
    "search_region_too_small": (
        "a marker is too large or too close to the edge",
        "Set smaller markers, further away from the edge, on the ROI page.",
    ),
}


@dataclass(frozen=True)
class HealthLimits:
    """When a rejected or missing reading becomes a problem."""

    max_reading_age_s: float
    max_rejections: int
    triggered_only: bool  # readings come from MQTT triggers only


@dataclass(frozen=True)
class HealthSnapshot:
    """The part of the service state that decides about the health."""

    pipeline_status: str
    last_good_reading: datetime | None  # local time, only to be shown; None if there is none
    reading_age_s: float | None  # None: no reading was accepted, or its time is unknown (elapsed.py)
    uptime_s: float
    ready_s: float | None = None  # how long readings have been possible; None: since the start
    reset_age_s: float | None = None
    setup_missing: str | None = None
    camera_refused: str | None = None  # why the configured camera address must not be contacted
    model_refused: str | None = None  # which active model cannot be used, and why (model_outputs.py)
    failure_stage: str | None = None
    failure_detail: str | None = None
    consecutive_failures: int = 0
    consecutive_rejections: int = 0
    rejection_reason: str | None = None
    waiting_age_s: float | None = None  # a doubtful step waits for more readings (plausibility.py)
    image_unchanged_s: float = 0  # how long the readings have got the same image (image_watch.py)
    value_lost: bool = False  # the stored value could not be read and none was accepted since (persistence.py)
    first_value_by_hand: bool = False  # a start model reads the digits, so no reading gives a first value
    storage_error: str | None = None  # why the value, or a reset, could not be stored (persistence.py)
    dials_contradict: Contradiction | None = None  # a dial that keeps contradicting the next one (dial_fit.py)


@dataclass(frozen=True)
class HealthResult:
    """Problem flag, reason code (``ok`` when healthy), text for people and the last accepted reading."""

    problem: bool
    reason: str
    message: str
    hint: str
    last_good_reading: str | None
    age_seconds: int | None

    def as_dict(self) -> dict:
        return asdict(self)


def limits_from_config(config: dict) -> HealthLimits:
    """Thresholds from the optional ``health`` section; the age limit follows the trigger mode when unset."""
    health = config.get("health") or {}
    trigger = config.get("trigger") or {}
    triggered_only = trigger.get("mode", "mqtt") == "mqtt"
    max_age_minutes = health.get("max_reading_age_minutes")
    if max_age_minutes is not None:
        max_age_s = max_age_minutes * 60
    elif triggered_only:
        max_age_s = TRIGGERED_READING_AGE_S
    else:
        max_age_s = max(MIN_READING_AGE_S, 3 * trigger.get("cyclic_interval", 300))
    max_rejections = health.get("max_consecutive_rejections")
    return HealthLimits(max_age_s, DEFAULT_MAX_REJECTIONS if max_rejections is None else max_rejections, triggered_only)


def format_age(seconds: float) -> str:
    """Age in the two largest useful units: ``45 s``, ``12 min``, ``3 h 5 min``, ``2 d 4 h``."""
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h" if hours else f"{days} d"


def _with_detail(text: str, detail: str | None, separator: str = ": ") -> str:
    detail = (detail or "").strip().rstrip(".")
    return f"{text}{separator}{detail}." if detail else f"{text}."


def evaluate(snapshot: HealthSnapshot, limits: HealthLimits, now: datetime) -> HealthResult:
    """Health of the snapshot. ``now`` only checks the time that is shown, all ages are in the snapshot."""
    age = snapshot.reading_age_s
    last_good = None
    if snapshot.last_good_reading and age is not None:
        last_good = snapshot.last_good_reading.astimezone()
        if last_good > now.astimezone():  # accepted before the clock was set back
            last_good = now.astimezone() - timedelta(seconds=age)

    def result(reason: str, message: str, hint: str) -> HealthResult:
        return HealthResult(
            problem=reason != "ok",
            reason=reason,
            message=message,
            hint=hint,
            last_good_reading=last_good.isoformat(timespec="seconds") if last_good else None,
            age_seconds=int(age) if age is not None else None,
        )

    if snapshot.setup_missing:
        return result(
            "setup_incomplete",
            _with_detail("Setup is not finished", snapshot.setup_missing),
            "Finish the setup on the ROI and Training pages.",
        )

    if snapshot.model_refused:
        return result(
            "model_refused",
            _with_detail("A recognition model cannot be used", snapshot.model_refused),
            "Activate another model on the Training page. To keep this one, restore its metadata.json or correct the "
            "class list in the configuration, then restart the container.",
        )

    if snapshot.camera_refused:
        return result(
            "camera_address_refused",
            _with_detail("The camera address is not allowed", snapshot.camera_refused),
            "Enter another address in the setup wizard or on the Config page. Trying again does not help.",
        )

    if snapshot.pipeline_status in ("STALE", "FAILED"):
        text, hint = FAILURE_TEXTS.get(snapshot.failure_stage or "", FAILURE_TEXTS["internal"])
        detail = snapshot.failure_detail
        if snapshot.failure_stage == "alignment":
            detail, hint = ALIGNMENT_TEXTS.get(detail or "", (detail, hint))
        if snapshot.pipeline_status == "STALE":
            reason = "pipeline_stale"
            if snapshot.failure_stage == "alignment":
                text += f" {snapshot.consecutive_failures} times in a row"
        else:
            reason = "pipeline_failed"
        return result(reason, _with_detail(text, detail), hint)

    if snapshot.value_lost:  # at once: Home Assistant still shows the value from before
        return result(
            "value_lost",
            "The stored meter value could not be read and is lost.",
            "Enter the value of the meter on the Config page. That ends the wait at once. "
            + (
                "No reading counts before, because a start model reads the digits."
                if snapshot.first_value_by_hand
                else "Otherwise a reading counts again when all digits are clear and three readings in a row agree."
            ),
        )

    if snapshot.image_unchanged_s > limits.max_reading_age_s:  # before the rejections, because it can be their cause
        return result(
            "image_repeated",
            f"The camera has sent the same image for {format_age(snapshot.image_unchanged_s)}.",
            "Check that the camera still takes pictures, and restart it if it does not. If it takes them less often on "
            "purpose, set health.max_reading_age_minutes in the configuration to a longer time.",
        )

    if snapshot.consecutive_rejections >= limits.max_rejections:
        return result(
            "rejected_repeatedly",
            _with_detail(
                f"The last {snapshot.consecutive_rejections} readings were rejected", snapshot.rejection_reason
            ),
            "Compare the last reading with the meter. If the reading is right, set the meter value on the Config page. "
            f"{MISREAD}",
        )

    # Without an accepted reading the age counts from the reset, or from when readings became possible.
    ready = min(t for t in (snapshot.ready_s, snapshot.uptime_s) if t is not None)
    waited = age
    if waited is None:
        waited = min(t for t in (snapshot.reset_age_s, ready) if t is not None)
    in_grace = ready < STARTUP_GRACE_S
    unsettled = waited
    if snapshot.waiting_age_s is not None:
        # A step that waits is accepted about three intervals after the last value: that alone is no problem.
        # The time does not start again with every new step, so a wait without an end is reported.
        unsettled = min(waited, snapshot.waiting_age_s)
    if unsettled > limits.max_reading_age_s and not in_grace:
        return result(
            "reading_too_old",
            f"No reading was accepted for {format_age(waited)}.",
            (
                "Check that the trigger messages still arrive over MQTT."
                if limits.triggered_only
                else "Check the container log and try Read Now."
            ),
        )

    contradiction = snapshot.dials_contradict
    if contradiction:
        return result(
            "dials_contradict",
            f"{contradiction.dial} has contradicted {contradiction.neighbour} by {contradiction.difference:.2f} in the "
            f"last {RUN} readings, so the value can be wrong by {contradiction.step} m³.",
            "Compare the value with the meter and correct it if it is wrong. Then calibrate the dials again on the "
            "Calibration page.",
        )

    if snapshot.storage_error:  # at once, but last: what is shown is right until a restart
        return result(
            "value_not_stored",
            f"The meter value cannot be stored ({snapshot.storage_error}), so a restart brings back an older one or none.",
            "Make sure that the data directory has free space and can be written. "
            "The app tries again after every reading, and the problem then ends by itself.",
        )

    return result("ok", "The reading is current.", "")
