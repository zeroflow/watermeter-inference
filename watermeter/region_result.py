"""What a search for regions means for the owner: how it compares with the saved regions, and what the page says."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from .picture_geometry import Geometry, carry
from .position_utils import regions_to_check, saved_regions
from .region_search import Regions, match

MAX_DIGITS = 6  # that the page can show
# Largest distance between a saved and a found box that still is the same place: in box sizes for dials, in distances
# between two wheels for digits. Seen: up to 0.15 and 0.23; at least 0.6 for boxes of an earlier camera position.
MAX_OFF = 0.3


@dataclass(frozen=True)
class Kind:
    """One kind of regions. ``keep``: whether the saved ones are suggested."""

    found: list[dict]
    saved: list[dict]  # where they are in the image that the page shows
    keep: bool
    text: str
    first: int = 0  # of the found digits: the suggested ones
    last: int = -1


def carried(config: Mapping, name: str, before: Geometry | None, after: Geometry) -> list[dict]:
    """Saved regions in the image with another correction. Empty if they were edited by hand and are unusable."""
    try:
        regions = [
            {key: float(region[key]) for key in ("x", "y", "width", "height")}
            for region in saved_regions(config.get("detection") or {}, name)
        ]
        if not all(region["width"] > 0 and region["height"] > 0 for region in regions):
            return []
        return [carry(region, before, after) for region in regions] if before else regions
    except (ArithmeticError, KeyError, TypeError, ValueError):
        return []


def compare(config: Mapping, found: Regions, saved: Mapping[str, list[dict]]) -> dict[str, dict]:
    """Every kind with the suggested choice and its text. ``saved`` comes from ``carried``."""
    to_check = regions_to_check(config)
    step = (found.digits[-1]["x"] - found.digits[0]["x"]) / (len(found.digits) - 1) if len(found.digits) > 1 else None
    wheels = match(saved["digits"], found.digits, MAX_OFF, step)
    dials = match(saved["analogs"], found.dials, MAX_OFF)
    kinds = {
        "digits": _digits(found.digits, saved["digits"], wheels, "digits" in to_check),
        "analogs": _dials(found.dials, saved["analogs"], dials is not None, "analogs" in to_check),
        "markers": _markers(
            found.markers,
            saved["markers"],
            # Nothing else shows whether they belong to this picture
            dials is not None or (not saved["analogs"] and wheels is not None),
            "markers" in to_check,
        ),
    }
    return {name: asdict(kind) for name, kind in kinds.items()}


def count(number: int, one: str) -> str:
    return f"{number} {one}{'' if number == 1 else 's'}"


def summary(found: Regions) -> str:
    """The first sentence of the result."""
    parts = [count(len(boxes), one) for boxes, one in ((found.digits, "digit"), (found.dials, "dial")) if boxes]
    return f"Found: {' and '.join(parts)}. Compare this with your meter."


def _digits(found: list[dict], saved: list[dict], wheels: Sequence[int] | None, check: bool) -> Kind:
    last = len(found) - 1
    first = max(0, last + 1 - (len(saved) or MAX_DIGITS))
    if not found:
        text = "No digits found. "
        text += "Your boxes stay as they are." if saved else "They have to stand in windows of their own. Draw them."
    elif wheels is not None and list(wheels) == list(range(wheels[0], wheels[0] + len(wheels))):
        first, last = wheels[0], wheels[-1]
        text = _check_text("digits") if check else "Your digits fit the image."
    elif saved:
        wheels, text = None, _misfit_text("digits")
    else:
        text = "Which digits do you want to read?"
    return Kind(found, saved, bool(saved) and (not found or (wheels is not None and not check)), text, first, last)


def _dials(found: list[dict], saved: list[dict], fits: bool, check: bool) -> Kind:
    if not found:
        text = f"No dials found. {'Your boxes stay as they are.' if saved else 'Draw them.'}"
    elif len(found) < len(saved):  # every name behind a missing dial would be wrong
        text = f"{count(len(found), 'dial')} found, {len(saved)} are saved. Your boxes stay as they are."
    elif fits:
        text = _check_text("dials") if check else "Your dials fit the image."
    elif saved:
        text = _misfit_text("dials")
    else:
        text = "Compare the names with the print on the meter."
    return Kind(found, saved, bool(saved) and (len(found) < len(saved) or (fits and not check)), text)


def _markers(found: list[dict], saved: list[dict], fits: bool, check: bool) -> Kind:
    if not found:
        text = "No good markers found. "
        text += "Your markers stay as they are." if saved else "Draw them."
    elif fits:
        text = _check_text("markers") if check else "Your markers fit the image."
    elif saved:
        text = _misfit_text("markers")
    else:
        text = "Two details that help to align every image."
    return Kind(found, saved, bool(saved) and (not found or (fits and not check)), text)


def _misfit_text(kind: str) -> str:
    return f"Your {kind} do not fit this image. They were set for another one."


def _check_text(kind: str) -> str:
    return f"Your {kind} have to be checked. They seem to fit the image."
