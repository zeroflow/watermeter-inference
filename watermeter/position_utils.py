"""
Utility functions for computing position IDs from watermeter config.

Extracts the duplicated logic for determining digit and arrow (analog) IDs
that was previously spread across multiple methods in WatermeterService.
"""

import logging
import math
from collections.abc import Mapping
from typing import Dict, List, NamedTuple, Optional, Tuple

from .findings import note, to_finding
from .whole_number import find_whole_number, to_digits

logger = logging.getLogger(__name__)

REGIONS = ("markers", "digits", "analogs")  # kinds of saved regions, by their key under detection


class DialDoubts(NamedTuple):
    """What speaks against the dials in arrows_mode 'calibrated'. For the note on Home; no reading depends on it."""

    uncalibrated: tuple[str, ...] = ()
    no_needle: tuple[str, ...] = ()  # hardly any needle colour in the last reading
    progress: str = ""  # of the calibration: "collecting", "running", "failed" or nothing
    misfit: tuple[tuple[str, float], ...] = ()  # calibrated, but keeps contradicting the next dial (dial_fit.py)
    outdated: str = ""  # why the calibration does not belong to the picture, see CameraPosition.mismatch


def saved_regions(detection: Mapping, name: str) -> list:
    """The saved regions of a kind (one of REGIONS), or an empty list."""
    section = detection.get(name)
    found = section if name == "markers" else section.get("rois") if isinstance(section, Mapping) else None
    return found if isinstance(found, list) else []


def regions_to_check(config: Mapping) -> list[str]:
    """The saved regions that the owner has to check after a changed correction."""
    detection = config.get("detection") or {}
    named = detection.get("regions_to_check")
    return [name for name in REGIONS if isinstance(named, list) and name in named and saved_regions(detection, name)]


def region_checked(config: dict, name: str) -> None:
    """Note in a config that is about to be saved that a kind of regions was saved anew or deleted."""
    detection = config.get("detection") or {}
    named = detection.get("regions_to_check")
    if named is None:
        return
    rest = [other for other in named if other in REGIONS and other != name] if isinstance(named, list) else []
    if rest:
        detection["regions_to_check"] = rest
    else:
        del detection["regions_to_check"]


def get_position_ids(config: Dict) -> Tuple[List[str], List[str]]:
    """
    Compute digit and arrow position IDs from watermeter config.

    Supports two modes:
    - process_separate=True: IDs come from config["images"]["digits"] and
      config["images"]["arrows"] arrays directly.
    - process_separate=False (default): IDs are generated from
      detection.digits.count and detection.analogs.count as
      "digit_1", "digit_2", ... and "analog_1", "analog_2", ...

    Args:
        config: The watermeter configuration dict.

    Returns:
        (digit_ids, arrow_ids) — two lists of position ID strings.
    """
    process_separate = config["images"].get("process_separate", False)

    if process_separate:
        digit_ids = config["images"]["digits"]
        arrow_ids = config["images"]["arrows"]
    else:
        detection = config.get("detection", {})
        digit_count = detection.get("digits", {}).get("count", 0)
        analog_count = detection.get("analogs", {}).get("count", 0)
        digit_ids = [f"digit_{i + 1}" for i in range(digit_count)]
        arrow_ids = [f"analog_{i + 1}" for i in range(analog_count)]

    return digit_ids, arrow_ids


def _round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def resolve_arrows(arrows: List[float]) -> List[int]:
    """Carry-aware integer per dial (0.1 dial first), resolved finest to coarsest.

    Each dial should read ``int + resolved_finer / 10``; using the *resolved* finer
    value (not its raw reading) keeps a just-rolled-over dial from dragging the
    next coarser one down by a unit.
    """
    if not arrows:
        return []
    ints = [0] * len(arrows)
    resolved = arrows[-1]
    ints[-1] = int(math.floor(arrows[-1])) % 10
    for i in range(len(arrows) - 2, -1, -1):
        ints[i] = _round_half_up(arrows[i] - resolved / 10) % 10
        resolved = ints[i] + resolved / 10
    return ints


# Diagnostic only: a dial deviating this much from its cascade expectation contradicts its finer neighbour.
PAIR_INCONSISTENCY = 0.35


def expected_arrows(arrows: List[float], ints: List[int]) -> List[float]:
    """Where each dial but the finest should stand: ``int[i] + resolved_finer / 10``."""
    expected: List[float] = []
    resolved = arrows[-1] if arrows else 0.0
    for i in range(len(arrows) - 2, -1, -1):
        resolved = ints[i] + resolved / 10
        expected.append(resolved)
    return list(reversed(expected))


def arrow_pair_deviations(arrows: List[float], ints: List[int]) -> List[float]:
    """Circular deviation of each dial from ``expected_arrows``, one per adjacent pair."""
    diffs = [abs(arrow - expected) % 10 for arrow, expected in zip(arrows, expected_arrows(arrows, ints))]
    return [min(diff, 10 - diff) for diff in diffs]


SURE = 0.8  # confidence that makes a digit clear if the classifier did not say which digit it has read


def _read_digit(prediction: Dict, config: Dict) -> Optional[int]:
    """The digit that counts as read, or None if the model has no clear favourite among the digits."""
    if "digit" in prediction:
        return None if prediction["digit"] is None else int(prediction["digit"])
    needed = min(config.get("inference", {}).get("confidence_threshold", SURE), SURE)
    if prediction["class"] == "NAN" or prediction.get("confidence", 1.0) < needed:
        return None
    return int(prediction["class"])


def _open_number_note(
    predictions: Dict[str, Dict],
    digit_ids: List[str],
    read: List[Optional[int]],
    frac: float,
    possible: List[int],
) -> str:
    """Why the whole number stays open. It names the digit that would decide."""
    count = len(read)
    ambiguous = len(possible) > 1
    if ambiguous:
        low, high = (to_digits(number, count) for number in possible[:2])
        i = max(i for i in range(count) if low[i] != high[i])
    else:
        i = read.index(None) if None in read else count - 1
    position = digit_ids[i]
    cls = str(predictions[position]["class"])
    if ambiguous:
        values = [round(number % 10**count + frac, 4) for number in possible[:2]]
        text = f"{position} does not decide between {values[0]:.4f} and {values[1]:.4f}"
        return note(text, "digit_ambiguous", position=position, value=cls, possible=values)
    unclear = "NAN digit" if cls == "NAN" else f"{position}={cls}"
    return note(f"{unclear} inconsistent with previous value", "digit_contradicts", position=position, value=cls)


def calculate_total(
    config: Dict,
    predictions: Dict[str, Dict],
    previous_value: Optional[float] = None,
    *,
    hours: Optional[float] = None,
    log_level: int = logging.INFO,
) -> Tuple[Optional[float], Dict]:
    """
    Calculate the meter total, carry-aware (see docs/plans/2026-10-04-reading-plausibility-cascade-design.md
    for the dials and whole_number.py for the digits).

    Shared implementation used by WatermeterService, CorrectionEngine and the one-shot CLI.

    Args:
        config: The watermeter configuration dict.
        predictions: Position ID -> prediction dict with at least "class". Discrete classifier arrow
            predictions also carry "bin_width" (their class is the floor of the needle position) and are
            centred by half a bin; continuous (regressor/OpenCV) predictions are used as-is.
        previous_value: Last accepted reading, used to resolve NAN digits and rolling wheels.
        hours: Time since it was accepted; None if unknown. After a gap several whole numbers can be possible.
        log_level: Level of the "Calculated total" line (INFO on the main path, which replay scripts
            parse; hypothesis evaluation such as the correction engine passes DEBUG).

    Returns:
        (total or None if unresolvable,
         {"digits": resolved digits, "arrows": arrow floats (centred if discrete), "notes": [...],
          "findings": the notes as data, "raw_total": float or None,
          "unread": positions of the digits that do not count as read,
          "rolled_over": the meter passed its highest value since the previous})
    """
    digit_ids, arrow_ids = get_position_ids(config)
    notes: List[str] = []
    invalid = False

    raw_digits: List[Optional[int]] = []
    for image_id in digit_ids:
        if image_id not in predictions:
            notes.append(note(f"{image_id}: missing prediction", "not_read", position=image_id))
            invalid = True
            continue
        cls = predictions[image_id]["class"]
        if cls == "ERROR":
            notes.append(note(f"{image_id}: inference error", "not_read", position=image_id, value="ERROR"))
            invalid = True
        elif cls == "NAN":
            logger.warning(f"{image_id} is NAN (wheel between digits)")
            raw_digits.append(None)
        elif isinstance(cls, str) and cls.isascii() and cls.isdigit() and len(cls) == 1:
            raw_digits.append(int(cls))
        else:
            notes.append(note(f"{image_id}: no reading ({cls})", "not_read", position=image_id, value=str(cls)))
            invalid = True

    arrows: List[float] = []
    used_arrow_ids: List[str] = []
    for image_id in arrow_ids:
        if image_id not in predictions:
            notes.append(note(f"{image_id}: missing prediction", "not_read", position=image_id))
            invalid = True
            continue
        cls = predictions[image_id]["class"]
        if cls == "ERROR":
            notes.append(note(f"{image_id}: inference error", "not_read", position=image_id, value="ERROR"))
            invalid = True
            continue
        try:
            value = float(cls)
        except (TypeError, ValueError):
            value = math.nan
        if not math.isfinite(value):
            notes.append(note(f"{image_id}: no reading ({cls})", "not_read", position=image_id, value=str(cls)))
            invalid = True
        else:
            # Discrete classifier labels are floored (class k = needle in [k, k + bin_width)): centre them.
            bin_width = predictions[image_id].get("bin_width") or 0.0
            if bin_width:
                value = (value + bin_width / 2) % 10
            arrows.append(value)
            used_arrow_ids.append(image_id)

    read: List[Optional[int]] = []  # by digit position, None if it does not count as read

    def unread() -> List[str]:
        return [image_id for image_id, digit in zip(digit_ids, read) if digit is None]

    def unresolved() -> Tuple[None, Dict]:
        logger.warning(f"Reading unresolved: {'; '.join(notes)}")
        findings = [to_finding(n) for n in notes]
        return None, {
            "digits": [],
            "arrows": arrows,
            "notes": notes,
            "findings": findings,
            "raw_total": None,
            "unread": unread(),
            "rolled_over": False,
        }

    if invalid:
        return unresolved()

    ints = resolve_arrows(arrows)
    expected = expected_arrows(arrows, ints)
    for i, dev in enumerate(arrow_pair_deviations(arrows, ints)):
        if dev > PAIR_INCONSISTENCY:
            position, neighbour = used_arrow_ids[i], used_arrow_ids[i + 1]
            notes.append(
                note(
                    f"{position}/{neighbour} inconsistent ({dev:.2f})",
                    "dials_mismatch",
                    position=position,
                    value=str(predictions[position]["class"]),
                    neighbour=neighbour,
                    neighbour_value=str(predictions[neighbour]["class"]),
                    expected=round(expected[i], 4),
                )
            )
    frac = round(sum(v * 10 ** (-(i + 1)) for i, v in enumerate(ints)), len(ints))
    # Unrounded: the finest dial with its fraction
    raw_frac = sum(v * 10 ** (-(i + 1)) for i, v in enumerate([*ints[:-1], *arrows[-1:]]))
    read = [_read_digit(predictions[image_id], config) for image_id in digit_ids]
    rolled_over = False

    if previous_value is None or not arrows:  # nothing to compare with: the digits count as they are shown
        if None in raw_digits:
            position = digit_ids[raw_digits.index(None)]
            text = "unresolved NAN digit without carry context"
            notes.append(note(text, "digit_unresolved", position=position, value="NAN"))
            return unresolved()
        digits = [d for d in raw_digits if d is not None]
    else:
        number, possible = find_whole_number(read, frac, previous_value, hours, config.get("plausibility", {}))
        if number is None:
            notes.append(_open_number_note(predictions, digit_ids, read, frac, possible))
            return unresolved()
        rolled_over = number >= 10 ** len(read) > previous_value
        if number < 0:  # a step back across zero: the value stops there
            number, frac, raw_frac = 0, 0.0, 0.0
        digits = to_digits(number, len(read))
        # An unclear digit is shown as the class says; only a different result is worth a note
        classes = [str(predictions[image_id]["class"]) for image_id in digit_ids]
        seen = [str(d) if d is not None else "?" if cls == "NAN" else cls for d, cls in zip(read, classes)]
        used = [str(d) for d in digits]
        if seen != used:
            shown_text, used_text = "".join(seen), "".join(used)
            i = max(i for i in range(len(used)) if seen[i] != used[i])
            notes.append(
                note(
                    f"integer part from carry context: {shown_text} → {used_text}",
                    "digits_from_dials",
                    position=digit_ids[i],
                    value=classes[i],
                    expected=used[i],
                    shown=shown_text,
                    used=used_text,
                )
            )

    integer = sum(d * 10 ** (len(digits) - 1 - i) for i, d in enumerate(digits))
    total = round(integer + frac, len(arrows))
    raw_total = float(integer + raw_frac)

    logger.log(log_level, f"Calculated total: {total:.4f} m³")
    findings = [to_finding(n) for n in notes]
    return total, {
        "digits": digits,
        "arrows": arrows,
        "notes": notes,
        "findings": findings,
        "raw_total": raw_total,
        "unread": unread(),
        "rolled_over": rolled_over,
    }
