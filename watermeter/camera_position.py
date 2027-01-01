"""Knows whether the camera was moved, and which images and which calibration belong to its present position.

A *view* is one reference picture. A calibration belongs to a view, because its centres are pixels. A *position* is a
place of the camera. Collected and archived images belong to a position, because they are stored as they came and are
aligned again each time. A position has several views if the picture shifted a little and the owner says that the
camera was not moved.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import logging
import math
import os
import re
import tempfile
import threading
import uuid
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np

from .feature_alignment import FeatureAligner
from .image_pipeline import decode_image
from .json_files import cause, keep_aside, read_json, write_json

logger = logging.getLogger(__name__)

DATA_DIR = Path("/data")
FIRST = "first"  # the view at the update to this version; files without a view belong to it
EARLIER = "earlier"  # of images that were found to show another position at the update
VERSION = 1

# Largest way of a point of the picture, in percent of its longer side. One real camera stayed below 0.06 for days and
# crept by 0.5 in twelve weeks; the smallest real adjustment was 14.
UNMOVED = 0.25
MOVED = 2.0

_VIEW = re.compile(r"[0-9a-f]{12}|first")
_SAMPLES = 9  # archived images that are looked at once, at the update

QUESTION_OPEN = "First say on the ROI page whether the camera was moved"


class Picture(NamedTuple):
    """What the pixels of a calibration depend on, beside the boxes. None: not known, so not checked."""

    view: str = FIRST
    rotation: float | None = None
    fisheye: float | None = None
    tilt_x: float = 0.0  # a calibration from before these settings was made without tilt
    tilt_y: float = 0.0

    @classmethod
    def from_dict(cls, raw: object) -> "Picture":
        raw = raw if isinstance(raw, dict) else {}
        tilt = (raw.get("tilt_x") or 0.0, raw.get("tilt_y") or 0.0)
        return cls(str(raw.get("view") or FIRST), raw.get("rotation"), raw.get("fisheye"), *tilt)


# While a reference image is replaced, or if the stored state is lost: no calibration fits
CHANGING = Picture("changing")


def shift(earlier: bytes, new: bytes) -> float | None:
    """How far the picture moved between two raw camera images, in percent. None if they cannot be compared."""
    try:
        before, after = decode_image(earlier), decode_image(new)
        if before is None or after is None:
            return None
        outcome = FeatureAligner(before).estimate(after)
        if not outcome.success:
            return None
        height, width = before.shape[:2]
        points = [[x * width, y * height] for x in (0.1, 0.5, 0.9) for y in (0.1, 0.5, 0.9)]
        grid = np.array(points, dtype=np.float64).reshape(-1, 1, 2)
        ways = np.linalg.norm(cv2.perspectiveTransform(grid, outcome.homography) - grid, axis=2)
        percent = float(ways.max()) / max(width, height) * 100
        return percent if math.isfinite(percent) else None
    except Exception as e:  # too few features, or anything else: the owner decides
        logger.info(f"Camera position: two images cannot be compared ({e})")
        return None


def _checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now() -> datetime:
    return datetime.now().astimezone()


def _first_state() -> dict:
    return {
        "version": VERSION,
        "reference": None,
        "view": FIRST,
        "views": {FIRST: {"position": FIRST}},
        "since": None,
        "question": None,
    }


def _check(state: dict) -> None:
    """Raise ValueError if the content is something else than this module writes."""
    views, question = state.get("views"), state.get("question")
    if state.get("version") != VERSION or not isinstance(views, dict) or state.get("view") not in views:
        raise ValueError("unknown structure")
    if not all(_VIEW.fullmatch(v) and isinstance(d, dict) and d.get("position") for v, d in views.items()):
        raise ValueError("unknown views")
    times = [state.get("since")]
    if question is not None:
        if not isinstance(question, dict) or question.get("earlier") not in views:
            raise ValueError("unknown question")
        times.append(question.get("since"))
    for time in times:
        if time is not None and (not isinstance(time, str) or datetime.fromisoformat(time).tzinfo is None):
            raise ValueError("unknown time")


class CameraPosition:
    """The only writer of camera_position.json and camera_views/. Can be used from any thread.

    ``in_use`` are the views that the calibration and the collected images belong to.
    """

    def __init__(self, data_dir: Path = DATA_DIR, clock: Callable[[], datetime] = _now):
        self.path = Path(data_dir) / "camera_position.json"
        self.views_dir = Path(data_dir) / "camera_views"
        self.reference_path = Path(data_dir) / "reference_raw.jpg"
        self._clock = clock
        self._lock = threading.RLock()  # held while a reference is compared and stored
        self._loaded: dict | None = None  # replaced as a whole, so it can be read without the lock
        self._damaged = False
        self._storing = False

    # ----- State -----

    @property
    def _state(self) -> dict:
        if self._loaded is None:
            with self._lock:
                if self._loaded is None:
                    self._loaded = self._load()
        return self._loaded

    def _load(self) -> dict:
        try:
            state = read_json(self.path)
            _check(state)
            return state
        except (FileNotFoundError, NotADirectoryError):
            return _first_state()
        except OSError as e:
            logger.warning(f"{self.path.name} cannot be read: {cause(e)}")
        except (ValueError, TypeError) as e:
            logger.warning(f"{self.path.name} is damaged ({e}); {keep_aside(self.path)}")
        # No calibration may be used before the reference was compared with the stored views
        self._damaged = True
        return {**_first_state(), "view": CHANGING.view, "views": {CHANGING.view: {"position": CHANGING.view}}}

    def _save(self, state: dict) -> None:
        write_json(self.path, state)
        self._loaded = state
        self._damaged = False

    @property
    def view(self) -> str:
        return self._state["view"]

    @property
    def question(self) -> dict | None:
        return copy.deepcopy(self._state["question"])

    @property
    def since(self) -> datetime | None:
        """Archived images count from here on. None: all of them."""
        since = self._state["since"]
        return datetime.fromisoformat(since) if since else None

    def same_position(self, view: str) -> bool:
        """Whether images of this view can be used for the present one. Not while the question is open."""
        state = self._state
        known = state["views"].get(view)
        return known is not None and known["position"] == state["views"][state["view"]]["position"]

    def picture(self, config: dict) -> Picture:
        """What a calibration has to be made for so that it fits now."""
        if self._storing:
            return CHANGING
        detection = config.get("detection") or {}
        keys = ("rotation", "fisheye_correction", "tilt_x", "tilt_y")
        return Picture(self.view, *(float(detection.get(key) or 0) for key in keys))

    def mismatch(self, made_for: Picture, now: Picture) -> str:
        """Why a calibration does not fit: "question", "moved", "shifted", "settings", or nothing if it does.

        "changing" while nobody knows, see CHANGING.
        """
        if now.view == CHANGING.view:
            return "changing"
        if made_for.view != now.view:
            if self._state["question"]:
                return "question"
            return "shifted" if self.same_position(made_for.view) else "moved"
        for made, present in zip(made_for[1:], now[1:]):
            if made is not None and present is not None and abs(made - present) > 1e-6:
                return "settings"
        return ""

    # ----- Views -----

    def _image(self, view: str) -> Path:
        return self.views_dir / f"{view}.jpg"

    def _store_image(self, view: str, data: bytes) -> None:
        self.views_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.views_dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o644)
            os.replace(tmp, self._image(view))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def _stored_views(self) -> list[str]:
        try:
            return sorted(p.stem for p in self.views_dir.glob("*.jpg") if _VIEW.fullmatch(p.stem))
        except OSError:
            return []

    def _clean_up(self) -> None:
        for view in self._stored_views():
            if view not in self._state["views"]:
                with contextlib.suppress(OSError):
                    self._image(view).unlink()

    def _shifts(self, views: Iterable[str], data: bytes) -> dict[str, float | None]:
        shifts = {}
        for view in dict.fromkeys(views):
            try:
                shifts[view] = shift(self._image(view).read_bytes(), data)
            except OSError as e:
                logger.warning(f"Camera position: the image of an earlier view cannot be read: {cause(e)}")
                shifts[view] = None
        return shifts

    # ----- A new reference image -----

    def _judge(self, data: bytes, in_use: set[str], taken: datetime) -> dict:
        """The state with this reference image. Stores the image of a new view, and nothing else."""
        old = self._state
        views, question = old["views"], old["question"]
        used = [v for v in sorted(in_use) if v in views]
        asked = [question["earlier"]] if question else []
        base = asked[0] if asked else old["view"]  # the last view that was certain
        base_since = question["since"] if question else old["since"]
        kept = list(dict.fromkeys([*used, *asked, old["view"]]))
        new = {**old, "reference": _checksum(data), "views": {v: views[v] for v in kept}}

        if old["reference"] is None and not self._image(FIRST).exists():
            if not self.reference_path.exists():  # the first one of all
                self._store_image(FIRST, data)
                return new
            self._store_image(FIRST, self.reference_path.read_bytes())  # the start could not do it

        shifts = self._shifts(kept, data)
        logger.info(f"Camera position: shift against earlier views in percent: {shifts}")
        # What is in use comes first, so a picture between two views goes back to the one that matters
        same = next((v for v in kept if shifts[v] is not None and shifts[v] <= UNMOVED), None)
        if same is not None:
            if same == old["view"]:
                return new
            returned = views[same]["position"] != views[base]["position"]
            new.update(view=same, question=None, since=self._later(taken, base_since) if returned else base_since)
            return self._drop_unused(new, used)

        view = uuid.uuid4().hex[:12]
        self._store_image(view, data)
        new["views"] = {**new["views"], view: {"position": view}}
        new.update(view=view, since=taken.isoformat(), question=None)
        # Asked only if images or a calibration of that position exist
        positions = {views[v]["position"] for v in used}
        unclear = [
            v
            for v in kept
            if views[v]["position"] in positions
            and (shifts[v] <= MOVED if shifts[v] is not None else views[v]["position"] == views[base]["position"])
        ]
        if unclear:
            earlier = min(unclear, key=lambda v: math.inf if shifts[v] is None else shifts[v])
            new["question"] = {
                "earlier": earlier,
                "since": base_since if views[earlier]["position"] == views[base]["position"] else taken.isoformat(),
                "reason": "unknown" if shifts[earlier] is None else "shifted",
            }
        return self._drop_unused(new, used)

    @staticmethod
    def _later(taken: datetime, since: str | None) -> str:
        """A reference that was put back by hand can carry an old time."""
        return max(taken, datetime.fromisoformat(since)).isoformat() if since else taken.isoformat()

    @staticmethod
    def _drop_unused(state: dict, used: list[str]) -> dict:
        needed = {state["view"], *used, *([state["question"]["earlier"]] if state["question"] else [])}
        return {**state, "views": {v: d for v, d in state["views"].items() if v in needed}}

    def new_reference(self, data: bytes, in_use: set[str], store: Callable[[], None]) -> None:
        """Compare a complete new reference image, and keep it with ``store``.

        Raises OSError if something cannot be stored. Then the earlier image and the earlier state stay.
        """
        with self._lock:
            before = self._state
            damaged = self._damaged
            taken = self._clock()
            state = self._rebuilt(data, taken) if self._is_lost() else self._judge(data, in_use, taken)
            self._storing = True  # a reading in between could be aligned with the old image
            try:
                self._save(state)
                store()
            except BaseException:
                self._loaded, self._damaged = before, damaged
                if not damaged:
                    with contextlib.suppress(OSError):  # otherwise the next start compares the image that is there
                        self._save(before)
                self._clean_up()
                raise
            finally:
                self._storing = False
            self._clean_up()

    def answer(self, moved: bool, about: str | None = None) -> bool:
        """Close the question. Returns False if there is none, or another one than ``about``, the view it was for."""
        with self._lock:
            state = self._state
            question = state["question"]
            if question is None or about not in (None, state["view"]):
                return False
            new = {**state, "question": None}
            if not moved:
                position = state["views"][question["earlier"]]["position"]
                new["views"] = {**state["views"], state["view"]: {"position": position}}
                new["since"] = question["since"]
            self._save(new)
            return True

    # ----- Start of the app -----

    def _is_lost(self) -> bool:
        """Whether there was a state that cannot be used any more."""
        return self._damaged or (self._state["reference"] is None and bool(self._stored_views()))

    def _rebuilt(self, data: bytes, taken: datetime) -> dict:
        """The state after the file was lost: known views are recognised again, and nothing is assumed."""
        stored = self._stored_views()
        shifts = self._shifts(stored, data)
        same = next((v for v in stored if shifts[v] is not None and shifts[v] <= UNMOVED), None)
        view = same or uuid.uuid4().hex[:12]
        if same is None:
            self._store_image(view, data)
        return {
            **_first_state(),
            "reference": _checksum(data),
            "view": view,
            "views": {v: {"position": v} for v in [*stored, view]},
            "since": taken.isoformat(),
        }

    def start(
        self,
        in_use: set[str],
        collected: Callable[[], list[Path]],
        archived: Callable[[datetime], list[Path]],
        on_outdated: Callable[[], None],
    ) -> None:
        """Compare a reference image that is not known yet. Blocks for some seconds at the first start after the update.

        Args:
            in_use: see the class.
            collected: images for the calibration, to be compared at the update.
            archived: archived images from before a time, likewise.
            on_outdated: called if the collected images show another position.
        """
        with self._lock:
            state = self._state
            try:
                data = self.reference_path.read_bytes()
                taken = datetime.fromtimestamp(self.reference_path.stat().st_mtime).astimezone()
            except FileNotFoundError:
                return
            if state["reference"] == _checksum(data):
                return
            if self._is_lost():
                new = self._rebuilt(data, taken)
            elif state["reference"] is None:
                self._store_image(FIRST, data)
                new = {**state, "reference": _checksum(data), "since": self._move_before(data, taken, archived)}
                self._check_collected(data, collected, on_outdated)
            else:
                new = self._judge(data, in_use, taken)
            self._save(new)
            self._clean_up()

    @staticmethod
    def _spread(files: list[Path], number: int) -> list[Path]:
        if len(files) <= number:
            return files
        return [files[round(i)] for i in np.linspace(0, len(files) - 1, number)]

    def _compare_files(self, data: bytes, files: list[Path]) -> Iterable[float]:
        for path in files:
            with contextlib.suppress(OSError):
                if (way := shift(data, path.read_bytes())) is not None:
                    yield way

    def _move_before(self, data: bytes, taken: datetime, archived: Callable[[datetime], list[Path]]) -> str | None:
        """The time of the reference if an archived image from before it shows another position. None otherwise."""
        try:
            samples = self._spread(archived(taken), _SAMPLES)
            return taken.isoformat() if any(way > MOVED for way in self._compare_files(data, samples)) else None
        except Exception as e:
            logger.warning(f"Camera position: the archive could not be checked: {cause(e)}")
            return None

    def _check_collected(
        self, data: bytes, collected: Callable[[], list[Path]], on_outdated: Callable[[], None]
    ) -> None:
        try:
            ways = list(self._compare_files(data, self._spread(collected(), 3)))
            if ways and min(ways) > MOVED:
                logger.info("The images collected for the calibration show an earlier camera position")
                on_outdated()
        except Exception as e:
            logger.warning(f"Camera position: the collected images could not be checked: {cause(e)}")


_camera_position = CameraPosition()


def get_camera_position() -> CameraPosition:
    """The process-wide instance."""
    return _camera_position
