"""Plausibility checking for watermeter readings.

Extracted from WatermeterService.check_consistency() and
WatermeterService.validate_plausibility().
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .findings import note
from .position_utils import get_position_ids
from .rate_tracker import RateTracker
from .reanchor import AgreeingSteps, ReanchorTracker
from .start_model_guard import MOST, StartModelGuard
from .whole_number import UNKNOWN_GAP_HOURS, wheel_at_rest

logger = logging.getLogger(__name__)

# A doubtful step counts when this many readings in a row agree
STEP_READINGS = 3


@dataclass
class PlausibilityResult:
    """Outcome of ``PlausibilityChecker.evaluate``.

    ``baseline`` is the value to adopt as the new previous value when ``is_valid``:
    the new reading, the held previous value (jitter), or the re-anchored reading.
    ``waiting``: not valid yet, but not rejected either. The next readings decide.
    """

    is_valid: bool
    warnings: List[str] = field(default_factory=list)
    baseline: Optional[float] = None
    reanchored: bool = False
    waiting: bool = False


class PlausibilityChecker:
    """Validates meter readings for consistency and plausibility.

    Args:
        config: Full application config dict.
        rate_tracker: Shared RateTracker instance for rate-based checks.
    """

    def __init__(self, config: dict, rate_tracker: RateTracker) -> None:
        self.config = config
        self._rate_tracker = rate_tracker
        self._reanchor: Optional[ReanchorTracker] = None
        self._reanchor_params: Optional[Tuple[int, float, float]] = None
        # Forward-rejected readings that agree with each other (catch-up after downtime)
        self._higher = AgreeingSteps()
        # Doubtful steps up, as the distance to the previous value
        self._steps = AgreeingSteps()
        self._guard = StartModelGuard()
        self._may_fall = True  # whether the run below the last value may move it, decided at its first reading

    def check_consistency(self, predictions: Dict[str, Dict]) -> List[str]:
        """Check consistency between adjacent positions.

        A position with fractional part >= 0.4 (representing .5) should have
        the next position's integer part >= 5 (upper half of dial).

        Args:
            predictions: Dict of prediction results keyed by position ID.

        Returns:
            List of warning messages.
        """
        warnings = []

        if not self.config["plausibility"].get("enable_consistency_check", True):
            return warnings

        digit_ids, arrow_ids = get_position_ids(self.config)
        all_ids = digit_ids + arrow_ids

        all_values = []
        for image_id in all_ids:
            if image_id in predictions:
                pred = predictions[image_id]
                if pred["class"] not in ["NAN", "ERROR"]:
                    if pred["model"] == "digits":
                        all_values.append((image_id, int(pred["class"])))
                    else:
                        all_values.append((image_id, float(pred["class"])))

        for i in range(len(all_values) - 1):
            current_id, current_val = all_values[i]
            next_id, next_val = all_values[i + 1]

            current_frac = current_val % 1
            current_has_half = current_frac >= 0.4

            next_int_part = int(next_val)
            next_is_upper_half = next_int_part >= 5

            if current_has_half != next_is_upper_half:
                msg = f"{current_id}={current_val} (half={current_has_half}) vs {next_id}={next_val} (upper={next_is_upper_half})"
                warnings.append(
                    note(
                        msg,
                        "half_mismatch",
                        position=current_id,
                        value=str(predictions[current_id]["class"]),
                        neighbour=next_id,
                        neighbour_value=str(predictions[next_id]["class"]),
                    )
                )
                logger.warning(f"Consistency check: {msg}")

        return warnings

    def validate_plausibility(
        self,
        new_value: float,
        previous_value: Optional[float],
        elapsed_s: Optional[float],
    ) -> Tuple[bool, List[str]]:
        """Backward-compatible wrapper around :meth:`evaluate`."""
        result = self.evaluate(new_value, previous_value, elapsed_s)
        return result.is_valid, result.warnings

    def reset_reanchor(self) -> None:
        """Forget all readings that were collected to move the baseline or to accept a step."""
        self._end_runs()
        self.end_wait()
        self._guard.reset()

    def end_wait(self) -> None:
        """A reading that could not be resolved ends the wait of a step, but no run that moves the baseline."""
        self._steps.reset()

    def _end_runs(self) -> None:
        if self._reanchor is not None:
            self._reanchor.reset()
        self._higher.reset()

    def _get_reanchor_tracker(self, config: dict, tolerance: float) -> Optional[ReanchorTracker]:
        required = int(config.get("reanchor_after", 6))
        if required <= 0:
            return None
        params = (required, float(config.get("reanchor_max_spread", 0.01)), tolerance)
        if self._reanchor is None or self._reanchor_params != params:
            self._reanchor = ReanchorTracker(required=params[0], max_spread=params[1], tolerance=params[2])
            self._reanchor_params = params
        return self._reanchor

    def evaluate(
        self,
        new_value: float,
        previous_value: Optional[float],
        elapsed_s: Optional[float],
        *,
        unread: Sequence[str] = (),
        rolled_over: bool = False,
        image: Optional[str] = None,
        start_model: bool = False,
    ) -> PlausibilityResult:
        """Validate a new reading; return validity, warnings and the baseline to adopt.

        ``elapsed_s``: time in which the water has flowed (elapsed.py). Unknown counts as a day, as for the whole number.
        ``unread``: positions of the digits that were not read clearly. On a meter without dials, a reading with such
        a digit does not count towards a move of the baseline. With dials, the digit has already been settled or
        refused, except without a previous value.
        ``rolled_over``: the meter passed its highest value and started at zero again since ``previous_value``.
        ``image``: id of the image. A further reading of the same one takes the place of the one before in all runs, so
        it does not count as agreement. Without an id every reading counts.
        ``start_model``: a start model reads the digits (start_models.py), so no reading can give the first value,
        and none moves a value by what a misread digit can cause (start_model_guard.py).
        """
        warnings: List[str] = []
        config = self.config["plausibility"]
        hours = UNKNOWN_GAP_HOURS if elapsed_s is None else elapsed_s / 3600

        tolerance = float(config.get("reverse_tolerance", 0.002))
        max_step = config["max_rate_per_reading"]
        if previous_value is None:
            return self._first_value(new_value, unread, tolerance, max_step, image, start_model)

        # Seen from the new cycle, the previous value of a meter that rolled over lies below zero
        digit_ids, arrow_ids = get_position_ids(self.config)
        start = previous_value - 10 ** len(digit_ids) if rolled_over else previous_value
        counts = not unread or bool(arrow_ids)

        guarded = start_model and bool(digit_ids)
        fall_allowed = True
        if guarded:
            step = new_value - start
            if self._guard.refuses(step, bool(arrow_ids)):
                self._end_runs()
                self.end_wait()
                msg = f"Not certain with a start model: {previous_value:.4f} → {new_value:.4f}"
                logger.error(msg)
                finding = note(msg, "start_model_doubt", value=new_value, previous=previous_value, change=step, most=MOST)
                return PlausibilityResult(False, [finding])
            fall_allowed = self._guard.may_fall(step, hours, config["max_rate_per_hour"])

        # Reverse detection with jitter band and re-anchoring
        if new_value < start and (config["enable_reverse_detection"] or not fall_allowed):
            self.end_wait()
            if new_value >= previous_value - tolerance:
                msg = f"Minor reverse (jitter): {previous_value:.4f} → {new_value:.4f}, holding previous value"
                warnings.append(note(msg, "small_step_back", value=new_value, previous=previous_value))
                logger.info(msg)
                self.reset_reanchor()
                return PlausibilityResult(True, warnings, baseline=previous_value)

            tracker = self._get_reanchor_tracker(config, tolerance)
            agreed = tracker is not None and counts and tracker.add(new_value, image)
            if tracker is not None and len(tracker.values) <= 1:
                self._may_fall = fall_allowed
            if agreed and self._may_fall:
                msg = (
                    f"Re-anchoring baseline {previous_value:.4f} → {new_value:.4f} "
                    f"after {tracker.required} consistent readings"
                )
                logger.warning(msg)
                tracker.reset()
                self._rate_tracker.reset()
                finding = note(
                    msg, "baseline_moved", value=new_value, previous=previous_value, readings=tracker.required
                )
                return PlausibilityResult(True, [finding], baseline=new_value, reanchored=True)

            msg = f"Reverse detected: {previous_value:.4f} → {new_value:.4f}"
            warnings.append(note(msg, "below_previous", value=new_value, previous=previous_value))
            logger.error(msg)
            return PlausibilityResult(False, warnings)

        # Rate check
        if config["enable_rate_limit"]:
            value_diff = new_value - start

            # Steps of a run add up: each one is compared with the reading before it, not with the previous value
            agrees = self._steps.continued_by(value_diff, tolerance, max_step, image)

            # Max rate per reading - immediate rejection (time-independent)
            if value_diff > max_step and not agrees:
                self.end_wait()
                caught_up = None
                if counts:
                    caught_up = self._forward_reanchor(new_value, value_diff, previous_value, hours, config, image)
                if caught_up is not None:
                    return caught_up
                msg = f"Change per reading too high: {value_diff:.4f} m³ (max: {config['max_rate_per_reading']})"
                warnings.append(
                    note(
                        msg,
                        "jump_too_high",
                        value=new_value,
                        previous=previous_value,
                        change=value_diff,
                        limit=config["max_rate_per_reading"],
                    )
                )
                logger.error(msg)
                return PlausibilityResult(False, warnings)

            doubtful = agrees or self._is_single_dial_step(value_diff, tolerance, len(arrow_ids))

            # Rate per hour - check against history if available
            if hours > 0:
                rate_per_hour = value_diff / hours
                if rate_per_hour > config["max_rate_per_hour"]:
                    doubtful = True
                    flow = {"value": new_value, "rate": rate_per_hour, "limit": config["max_rate_per_hour"]}
                    if len(self._rate_tracker) >= 2:
                        avg_rate = self._rate_tracker.average_rate_per_hour
                        if avg_rate is not None and avg_rate > config["max_rate_per_hour"]:
                            msg = f"Rate per hour too high: {rate_per_hour:.2f} m³/h (avg: {avg_rate:.2f}, max: {config['max_rate_per_hour']})"
                            warnings.append(note(msg, "flow_too_high", **flow))
                            logger.error(msg)
                            self.reset_reanchor()
                            return PlausibilityResult(False, warnings)
                        else:
                            avg_text = "N/A" if avg_rate is None else f"{avg_rate:.2f}"
                            msg = f"Rate spike: {rate_per_hour:.2f} m³/h (avg: {avg_text}, max: {config['max_rate_per_hour']})"
                            warnings.append(note(msg, "flow_high", **flow))
                            logger.warning(msg)
                    else:
                        msg = f"Rate per hour high (no history): {rate_per_hour:.2f} m³/h (max: {config['max_rate_per_hour']})"
                        warnings.append(note(msg, "flow_high", **flow))
                        logger.warning(msg)

            if doubtful and value_diff > tolerance:
                waiting = self._wait(new_value, value_diff, previous_value, tolerance, max_step, counts, image)
                if waiting is not None:
                    return waiting

        self.reset_reanchor()
        if rolled_over:
            self._rate_tracker.reset()  # its values belong to the cycle before
        return PlausibilityResult(True, warnings, baseline=new_value)

    def _first_value(
        self,
        new_value: float,
        unread: Sequence[str],
        tolerance: float,
        max_step: float,
        image: Optional[str],
        start_model: bool,
    ) -> PlausibilityResult:
        """Without a previous value nothing would notice a mistake: only a certain reading that repeats counts.

        No setting switches this off. A value entered by hand ends it.
        """
        digit_ids, arrow_ids = get_position_ids(self.config)
        if start_model and digit_ids:  # it repeats its mistakes, so readings that agree prove nothing
            self.reset_reanchor()
            msg = "The first value has to be entered by hand, because a start model reads the digits"
            logger.error(msg)
            return PlausibilityResult(False, [note(msg, "first_value_by_hand", value=new_value)])
        position = None
        if unread:
            position, why = unread[0], "is not clear"
        elif digit_ids and arrow_ids and not wheel_at_rest(round(new_value % 1, len(arrow_ids))):
            position, why = digit_ids[-1], "can be turning"
        if position is not None:
            self.reset_reanchor()
            msg = f"First value not certain: {position} {why}"
            logger.error(msg)
            finding = note(msg, "first_value_unclear", position=position, value=new_value, turning=not unread)
            return PlausibilityResult(False, [finding])

        waiting = self._wait(new_value, new_value, None, tolerance, max_step, True, image)
        if waiting is not None:
            return waiting
        logger.info(f"First value {new_value:.4f} accepted after {STEP_READINGS} agreeing readings")
        self.reset_reanchor()
        self._rate_tracker.add(new_value)
        return PlausibilityResult(True, [], baseline=new_value)

    @staticmethod
    def _is_single_dial_step(step: float, tolerance: float, dial_count: int) -> bool:
        """The first dial moved while all finer ones stand still: more often a misread dial than water."""
        tenths = round(step * 10)
        return dial_count > 1 and tenths >= 1 and abs(step - tenths / 10) <= tolerance + 1e-9

    def _wait(
        self,
        new_value: float,
        step: float,
        previous_value: Optional[float],
        tolerance: float,
        max_step: float,
        counts: bool,
        image: Optional[str],
    ) -> Optional[PlausibilityResult]:
        """Collect a doubtful reading. None as soon as ``STEP_READINGS`` readings in a row agree.

        ``step`` is the distance to the previous value, or the first value itself; compared are only the steps with
        each other.
        """
        self._end_runs()
        agreeing = 0
        if counts:
            agreeing = self._steps.add(step, tolerance, max_step, image)
        else:
            self.end_wait()
        if agreeing >= STEP_READINGS:
            return None
        missing = STEP_READINGS - agreeing
        what = "First value" if previous_value is None else f"Step of {step:.4f} m³ to"
        msg = f"{what} {new_value:.4f} waits for {missing} more agreeing reading(s)"
        logger.info(msg)
        finding = note(msg, "step_waits", value=new_value, previous=previous_value, change=step, missing=missing)
        return PlausibilityResult(False, [finding], waiting=True)

    def _forward_reanchor(
        self,
        new_value: float,
        value_diff: float,
        previous_value: float,
        hours: float,
        config: dict,
        image: Optional[str],
    ) -> Optional[PlausibilityResult]:
        """Catch the baseline up after downtime instead of rejecting every reading forever.

        Water used while the service was down shows up as one forward jump above
        ``max_rate_per_reading``. Re-anchor once ``reanchor_after`` consecutive rejected
        readings agree with each other (steps within ``max_rate_per_reading``, so 0.1-dial
        flips do not break the run) and the jump fits ``max_rate_per_hour`` over the time
        since the last accepted reading.
        Returns None while the reading stays rejected.
        """
        if self._reanchor is not None:
            self._reanchor.reset()
        required = int(config.get("reanchor_after", 6))
        step = config["max_rate_per_reading"]
        length = self._higher.add(new_value, step, step, image)
        if required <= 0 or length < required:
            return None

        if value_diff > config["max_rate_per_hour"] * hours:
            return None

        # Lowest value of the run, so the next reading does not look like a reverse
        baseline = min(self._higher.values)
        msg = (
            f"Re-anchoring baseline {previous_value:.4f} → {baseline:.4f} "
            f"after {length} consistent higher readings ({hours:.1f} h since last accepted)"
        )
        logger.warning(msg)
        finding = note(
            msg, "baseline_moved", value=baseline, previous=previous_value, readings=length
        )
        self._higher.reset()
        self._rate_tracker.reset()
        return PlausibilityResult(True, [finding], baseline=baseline, reanchored=True)
