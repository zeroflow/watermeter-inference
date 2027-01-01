"""Saves a new correction of the picture, new regions, or both, in one change of the config.

Saved regions are shares of the corrected image. They move along with the picture if the dials in the reference image
confirm that they belong to it. After the camera was mounted again they can still belong to the earlier picture; moving
them would then be wrong. In that case they keep their numbers, and ``detection.regions_to_check`` names them. Regions
that are saved anew were drawn in the new picture, so none of this applies to them.
"""

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import config_utils, watermeter_service
from .config_changes import change_config
from .image_pipeline import decode_image
from .json_files import cause
from .picture_geometry import Geometry, View, carry, correct, hits
from .position_utils import REGIONS, region_checked, regions_to_check, saved_regions
from .view_suggestion import NeedleColour, dial_centres

logger = logging.getLogger(__name__)

DATA_DIR = Path("/data")
# Largest distance between a dial and the centre of its box, in box sizes. Seen: up to 0.15 for boxes of the same
# camera position, and at least 0.6 for boxes of an earlier one.
MAX_OFF_CENTRE = 0.3

UNCHANGED, MOVED, TO_CHECK = "unchanged", "moved", "check"  # what happened to the regions


class ReferenceReplaced(Exception):
    """The reference image changed while its dials were searched, and again in every further attempt."""


class Outdated(Exception):
    """The reference image, the correction or the regions changed since the caller looked at them."""


class MarkersChanged(Exception):
    """The config is unchanged, but the images of the markers could not be put back. The message is for the user."""


class NotApplied(Exception):
    """The settings are saved, but the running service did not take it over. The message is for the user."""


@dataclass(frozen=True)
class _Reference:
    """The reference image, and the dials found in it. ``dials`` is None if nobody looked for them."""

    stamp: tuple | None = None
    image: np.ndarray | None = None
    dials: np.ndarray | None = None


def state_mark(config: Mapping) -> str:
    """Changes with the reference image, the correction and the regions. ``config`` is the saved one."""
    detection = config.get("detection") or {}
    parts = {key: detection.get(key) for key in ("rotation", "fisheye_correction", "tilt_x", "tilt_y", *REGIONS)}
    return hashlib.sha256(json.dumps([_stamp(), parts], sort_keys=True, default=str).encode()).hexdigest()


async def change_view(
    values: Mapping[str, float | None],
    regions: Mapping[str, list[dict]] | None = None,
    mark: str | None = None,
) -> str:
    """Save settings of the correction, and regions, and apply them to the running service.

    Args:
        values: new values by their key under ``detection``. None removes the setting.
        regions: new regions by their kind (REGIONS), as shares of the image with the new correction. A kind that is
            missing keeps its saved ones.
        mark: ``state_mark`` of what these values were made for.

    Returns:
        What happened to the saved regions that were kept: UNCHANGED, MOVED or TO_CHECK.

    Raises:
        Outdated, ReferenceReplaced, ImpossibleView, or what saving the config raises: everything is as it was.
        MarkersChanged, NotApplied: something is different now, and the message says what.
    """
    service = watermeter_service.get_service()
    regions = dict(regions or {})
    what = "The regions were" if regions else "The correction was"

    def apply(config: dict) -> None:
        try:
            service.reload_config(config)
        except Exception as e:
            logger.error(f"The saved settings were not applied completely: {e}")
            raise NotApplied(f"{what} saved, but not applied completely: {cause(e)}. Restart the app.") from e
        finally:
            service.invalidate_marker_cache()

    await asyncio.to_thread(service.keep_markers)
    detection = service.config.get("detection") or {}
    kept = any(saved_regions(detection, name) for name in REGIONS if name not in regions)
    search = bool(values) and kept and bool(saved_regions(detection, "analogs"))
    for _ in range(3):
        reference = await asyncio.to_thread(_read_reference, NeedleColour.from_config(service.config), search)
        try:
            outcome, _ = await change_config(partial(_save, values, regions, mark, reference), apply)
            logger.info(f"Saved: correction {dict(values)}, new {list(regions)}; other regions: {outcome}")
            break
        except ReferenceReplaced:
            search = True
    else:
        raise ReferenceReplaced("The reference image or the settings changed meanwhile. Nothing was saved. Try again.")
    if regions:
        await asyncio.to_thread(_write_previews, reference.image, View.from_config(service.config), regions)
    return outcome


def _stamp() -> tuple | None:
    try:
        stat = (DATA_DIR / "reference_raw.jpg").stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _read_reference(colour: NeedleColour, search: bool) -> _Reference:
    stamp = _stamp()
    try:
        image = decode_image((DATA_DIR / "reference_raw.jpg").read_bytes())
    except OSError:
        image = None
    if image is None:
        return _Reference(stamp, None, np.empty((0, 2)))
    return _Reference(stamp, image, dial_centres(image, colour) if search else None)


def _save(
    values: Mapping[str, float | None],
    regions: Mapping[str, list[dict]],
    mark: str | None,
    reference: _Reference,
    path: Path,
) -> str:
    """Runs with the lock of the config held, in a worker thread."""
    outcome = UNCHANGED
    put_back: list[Callable[[], None]] = []

    def update(config: Any) -> None:
        nonlocal outcome
        if mark is not None and mark != state_mark(config):
            raise Outdated("The image or the regions changed meanwhile. Nothing was saved. Search again.")
        before = _view(config)
        detection = config.setdefault("detection", {})
        for key, value in values.items():
            if value is None:
                detection.pop(key, None)
            else:
                detection[key] = value
        after = _view(config)
        if after is not None and reference.image is not None:
            height, width = reference.image.shape[:2]
            Geometry(after, width, height)  # raises ImpossibleView: a saved one would stop every reading
        kept = [name for name in REGIONS if name not in regions and saved_regions(detection, name)]
        if kept and (before is None or before != after):
            outcome = _carry_regions(config, kept, before, after, reference, put_back)
            if outcome == TO_CHECK:
                detection["regions_to_check"] = kept
        if regions:
            _put_regions(config, regions, after, reference, put_back)
        if not detection:
            del config["detection"]

    try:
        config_utils.update_config(path, update)
    except BaseException as error:
        try:
            for step in put_back:
                step()
        except OSError as e:
            logger.error(f"The images of the markers could not be put back: {e}")
            raise MarkersChanged(
                "Nothing was saved, but the images of the markers were changed. Save the markers again."
            ) from error
        raise
    return outcome


def _view(config: Mapping) -> View | None:
    try:
        return View.from_config(config)
    except (TypeError, ValueError):
        return None


def _put_regions(
    config: Any,
    regions: Mapping[str, list[dict]],
    view: View | None,
    reference: _Reference,
    put_back: list[Callable[[], None]],
) -> None:
    """Put new regions into ``config`` and cut the images of the markers."""
    if "markers" in regions:
        if reference.stamp != _stamp():
            raise ReferenceReplaced
        if reference.image is None or view is None:
            raise Outdated("There is no usable reference image. Nothing was saved. Select Reload image.")
        picture = correct(reference.image, view)
        for number, data in enumerate([_crop(picture, region) for region in regions["markers"]], start=1):
            put_back.append(_replace(DATA_DIR / f"marker_{number}.jpg", data))
    for name, places in regions.items():
        places = [dict(place) for place in places]  # without a common part, which YAML would write as an alias
        config["detection"][name] = places if name == "markers" else {"count": len(places), "rois": places}
        region_checked(config, name)


def _write_previews(image: np.ndarray | None, view: View, regions: Mapping[str, list[dict]]) -> None:
    """The small pictures of digits and dials. No reading needs them, so a fault does not matter."""
    try:
        picture = correct(image, view) if image is not None else None
        for name, file in (("digits", "digit"), ("analogs", "analog")):
            for number, region in enumerate(regions.get(name, []) if picture is not None else [], start=1):
                _replace(DATA_DIR / f"{file}_{number}.jpg", _crop(picture, region))
    except (OSError, ValueError, cv2.error) as e:
        logger.warning(f"The small pictures of the regions could not be stored: {e}")


def _carry_regions(
    config: Any,
    names: list[str],
    before: View | None,
    after: View | None,
    reference: _Reference,
    put_back: list[Callable[[], None]],
) -> str:
    """Move these kinds of regions and cut the images of the markers anew, or change nothing."""
    detection = config["detection"]
    dials = saved_regions(detection, "analogs")
    if before is None or after is None or not dials:
        return TO_CHECK
    if reference.dials is None or reference.stamp != _stamp():
        raise ReferenceReplaced
    if reference.image is None:
        return TO_CHECK
    height, width = reference.image.shape[:2]
    try:
        old, new = Geometry(before, width, height), Geometry(after, width, height)
        if not hits(dials, reference.dials, old, MAX_OFF_CENTRE):
            return TO_CHECK
        moved = {name: [carry(region, old, new) for region in saved_regions(detection, name)] for name in names}
        crops = []
        if "markers" in names and "markers" not in regions_to_check(config):  # otherwise they may show anything
            picture = correct(reference.image, after) if moved["markers"] else None
            crops = [_crop(picture, region) for region in moved["markers"]]
    except (ArithmeticError, KeyError, TypeError, ValueError, cv2.error) as e:  # regions that were edited by hand
        logger.info(f"The regions cannot be moved along: {e}")
        return TO_CHECK
    for number, data in enumerate(crops, start=1):
        put_back.append(_replace(DATA_DIR / f"marker_{number}.jpg", data))
    for name, regions in moved.items():
        for region, place in zip(saved_regions(detection, name), regions):
            region.update(place)
    return MOVED


def _crop(picture: np.ndarray, region: Mapping) -> bytes:
    """The image of a marker, cut at the same pixels as when it is saved on the ROI page."""
    height, width = picture.shape[:2]
    x, y = int(region["x"] * width), int(region["y"] * height)
    part = picture[y : y + int(region["height"] * height), x : x + int(region["width"] * width)]
    done, data = cv2.imencode(".jpg", part)
    if not done:
        raise ValueError("a marker cannot be stored")
    return data.tobytes()


def _replace(path: Path, data: bytes | None) -> Callable[[], None]:
    """Replace a file as a whole, or delete it (None). Returns what puts the earlier content back."""
    try:
        earlier = path.read_bytes()
    except FileNotFoundError:
        earlier = None
    if data is None:
        path.unlink(missing_ok=True)
    else:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
    return lambda: _replace(path, earlier) and None
