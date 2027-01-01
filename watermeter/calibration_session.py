"""Calibration frame collection + background calibration job for ``arrows_mode: calibrated``.

A session collects raw whole images into its own directory until a target (hours or aligned frames)
is reached, then runs the arrow calibration in a background thread. Raw frames (not crops) are kept,
so a ROI edit does not invalidate the collection; a move of the camera does (camera_position.py).
State survives restarts via a JSON file.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from watermeter.arrow_calibration import (
    CalibrationError,
    calibrate_from_archive,
    fits_worse,
    load_picture,
    load_pivot_overrides,
    load_previous,
    save_calibration,
)
from watermeter.calibrated_arrows import analog_rois_from_config, calibration_path
from watermeter.camera_position import EARLIER, FIRST, QUESTION_OPEN, Picture, get_camera_position

logger = logging.getLogger(__name__)

MIN_FRAMES = 20
MAX_FRAMES_TARGET = 5000
MAX_HOURS_TARGET = 336  # 14 days
MAX_CALIBRATION_FRAMES = 300  # frames used per calibration run (spread over the collection)
ROI_ID_RE = re.compile(r"^analog_\d+$")


class SessionError(Exception):
    """Invalid request (HTTP 400)."""


class SessionBusy(Exception):
    """Conflicting state: already collecting / job running / not collecting (HTTP 409)."""


def _idle_job() -> dict:
    return {"state": "idle", "started_at": None, "finished_at": None, "message": None, "progress": None}


def _initial_state() -> dict:
    return {
        "collecting": False,
        "started_at": None,
        "target": None,
        "frames": 0,
        "stored": 0,
        "stop_reason": None,
        "last_frame_at": None,
        "view": FIRST,  # of the camera, that the images belong to
        "job": _idle_job(),
        "pending_overrides": {},
    }


class CalibrationSession:
    """Owns the collection state, the frame directory and the calibration job."""

    def __init__(
        self,
        data_dir,
        get_config: Callable[[], dict],
        on_calibrated: Callable[[dict], None] | None = None,
        clock: Callable[[], datetime] = datetime.now,
        calibrate_fn=calibrate_from_archive,
        start_thread: bool = True,
    ):
        self.data_dir = Path(data_dir)
        self.state_path = self.data_dir / "calibration_collection.json"
        self.frames_dir = self.data_dir / "calibration_frames"
        self._get_config = get_config
        self._on_calibrated = on_calibrated
        self._clock = clock
        self._calibrate = calibrate_fn
        self._start_thread = start_thread
        self._lock = threading.RLock()
        self._state = self._load()

    # --- persistence ------------------------------------------------------------------------------

    def _load(self) -> dict:
        state = _initial_state()
        try:
            state.update(json.loads(self.state_path.read_text()))
        except FileNotFoundError:
            return state
        except (OSError, ValueError) as e:
            logger.warning(f"Calibration session state unreadable ({e}) -- starting fresh")
            return _initial_state()
        if (state.get("job") or {}).get("state") == "running":
            state["job"] = {**_idle_job(), "state": "failed", "message": "interrupted by restart"}
            self._state = state
            self._save()
        return state

    def _save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._state, indent=2))
        os.replace(tmp, self.state_path)

    def _now(self) -> datetime:
        """Timezone-aware now (the container runs in UTC; the browser shows local time)."""
        return self._clock().astimezone()

    def _now_iso(self) -> str:
        return self._now().isoformat(timespec="seconds")

    # --- collection -------------------------------------------------------------------------------

    def start(self, target_type: str, value) -> None:
        """Start a new collection (deletes the previous session's frames)."""
        if target_type == "frames":
            if not MIN_FRAMES <= int(value) <= MAX_FRAMES_TARGET or int(value) != value:
                raise SessionError(f"frame target must be {MIN_FRAMES}-{MAX_FRAMES_TARGET}")
            value = int(value)
        elif target_type == "hours":
            if not 1 <= float(value) <= MAX_HOURS_TARGET:
                raise SessionError(f"hour target must be 1-{MAX_HOURS_TARGET}")
            value = float(value)
        else:
            raise SessionError("target type must be 'hours' or 'frames'")
        if self._get_config().get("images", {}).get("process_separate", False):
            raise SessionError("calibration needs whole-image mode (images.process_separate: false)")
        with self._lock:
            if self._state["collecting"]:
                raise SessionBusy("already collecting")
            if self._state["job"]["state"] == "running":
                raise SessionBusy("calibration running")
            if self.frames_dir.exists():
                for f in self.frames_dir.glob("*.jpg"):
                    f.unlink()
            camera = get_camera_position()
            camera.answer(True)  # whoever starts again gives up the earlier images
            self._state.update(
                collecting=True,
                view=camera.view,
                started_at=self._now_iso(),
                target={"type": target_type, "value": value},
                frames=0,
                stored=0,
                stop_reason=None,
                last_frame_at=None,
            )
            self._save()
        logger.info(f"Calibration collection started (target {value} {target_type})")

    def stop(self) -> None:
        """End collecting, keep the frames."""
        with self._lock:
            if not self._state["collecting"]:
                raise SessionBusy("not collecting")
            self._state["collecting"] = False
            self._state["stop_reason"] = "stopped by user"
            self._save()
        logger.info("Calibration collection stopped")

    @property
    def view(self) -> str:
        with self._lock:
            return str(self._state["view"])

    @property
    def frames_usable(self) -> bool:
        """Whether the images show the present camera position. Not while it is unclear whether the camera was moved."""
        return get_camera_position().same_position(self.view)

    def frames_to_check(self) -> list[Path]:
        """The images to be compared at the update. None while collecting, which goes on."""
        with self._lock:
            return [] if self._state["collecting"] else self._frames()

    def mark_earlier(self) -> None:
        """The images were found to show an earlier camera position."""
        with self._lock:
            self._state["view"] = EARLIER
            self._save()

    def camera_changed(self) -> None:
        """A new reference image or an answer of the owner: end a collection whose camera position is gone."""
        with self._lock:
            if not self._state["collecting"] or self.frames_usable or get_camera_position().question:
                return
            self._state["collecting"] = False
            self._state["stop_reason"] = "the camera was moved"
            self._save()
        logger.info("Calibration collection ended: the camera was moved")

    def _elapsed(self) -> timedelta:
        started = datetime.fromisoformat(self._state["started_at"])
        if started.tzinfo is None:  # state written by an older version
            started = started.astimezone()
        return self._now() - started

    def _stop_reason(self) -> str | None:
        """Why collecting ends now: target reached or a storage limit (whatever the target type)."""
        target = self._state["target"] or {}
        if target.get("type") == "frames" and self._state["frames"] >= target["value"]:
            return "target reached"
        if target.get("type") == "hours" and self._elapsed() >= timedelta(hours=target["value"]):
            return "target reached"
        if self._state.get("stored", 0) >= MAX_FRAMES_TARGET:
            return f"storage limit reached ({MAX_FRAMES_TARGET} frames)"
        if self._elapsed() >= timedelta(hours=MAX_HOURS_TARGET):
            return f"time limit reached ({MAX_HOURS_TARGET} h)"
        return None

    def on_frame(self, image_bytes: bytes, aligned: bool) -> None:
        """Store one raw whole image while collecting; unaligned frames are kept but not counted."""
        with self._lock:
            if not self._state["collecting"]:
                return
            if not self.frames_usable:  # waits for the answer, or ends
                self.camera_changed()
                return
            self.frames_dir.mkdir(parents=True, exist_ok=True)
            stem = self._now().strftime("%Y%m%d-%H%M%S-%f")
            target, n = self.frames_dir / f"{stem}.jpg", 1
            while target.exists():  # same timestamp (coarse clock): keep both
                target, n = self.frames_dir / f"{stem}_{n}.jpg", n + 1
            target.write_bytes(image_bytes)
            self._state["stored"] = self._state.get("stored", 0) + 1
            if aligned:
                self._state["frames"] += 1
            self._state["last_frame_at"] = self._now_iso()
            reason = self._stop_reason()
            reached = reason is not None
            if reached:
                self._state["collecting"] = False
                self._state["stop_reason"] = reason
            self._save()
        if reached:
            logger.info(f"Calibration collection ended ({reason}) -- starting calibration")
            try:
                self.run()
            except SessionBusy:
                logger.info("Calibration already running -- it will produce the calibration")
            except SessionError as e:
                with self._lock:
                    self._state["job"] = {**_idle_job(), "state": "failed", "message": str(e)}
                    self._save()
                logger.warning(f"Automatic calibration not started: {e}")

    @property
    def progress(self) -> str:
        """ "collecting", "running", "failed" (the last calibration) or nothing."""
        with self._lock:
            job = (self._state.get("job") or {}).get("state")
            return "collecting" if self._state["collecting"] else job if job in ("running", "failed") else ""

    # --- calibration job --------------------------------------------------------------------------

    def _frames(self) -> list[Path]:
        return sorted(self.frames_dir.glob("*.jpg")) if self.frames_dir.exists() else []

    def frames_on_disk(self) -> int:
        return len(self._frames())

    def _check_can_run(self) -> None:
        if self._state["job"]["state"] == "running":
            raise SessionBusy("calibration already running")
        n = self.frames_on_disk()
        if n < MIN_FRAMES:
            raise SessionError(f"need at least {MIN_FRAMES} collected frames, have {n}")
        if get_camera_position().question:
            raise SessionBusy(QUESTION_OPEN)
        if not self.frames_usable:
            raise SessionError("The collected images belong to an earlier camera position. Collect new images")

    def run(self) -> None:
        """Start the calibration job (background thread unless start_thread=False)."""
        with self._lock:
            self._check_can_run()
            self._state["job"] = {**_idle_job(), "state": "running", "started_at": self._now_iso()}
            self._save()
        if self._start_thread:
            threading.Thread(target=self._job, name="arrow-calibration", daemon=True).start()
        else:
            self._job()

    def _progress(self, stage: str, done: int, total: int) -> None:
        with self._lock:  # in memory only; persisted at the next state change
            self._state["job"]["progress"] = {"stage": stage, "done": done, "total": total}

    def _merged_overrides(self, path: Path, picture: Picture) -> tuple[dict, list[str]]:
        """Centres set by hand in this picture, and the dials whose centre was set in another one."""
        camera = get_camera_position()
        merged, dropped = load_pivot_overrides(path), set()
        if merged and camera.mismatch(load_picture(path) or Picture(), picture):
            merged, dropped = {}, set(merged)
        for rid, ov in self._state["pending_overrides"].items():
            dropped.discard(rid)
            merged.pop(rid, None)
            if ov is None:
                continue
            if camera.mismatch(Picture.from_dict(ov.get("picture")), picture):
                dropped.add(rid)
            else:
                merged[rid] = {k: v for k, v in ov.items() if k != "picture"}  # the calibration has its own
        return merged, sorted(dropped)

    def _job(self) -> None:
        config = self._get_config()
        camera = get_camera_position()
        try:
            path = calibration_path(config)
            picture = camera.picture(config)
            with self._lock:
                overrides, dropped = self._merged_overrides(path, picture)
                decided = bool(self._state["pending_overrides"])  # the owner set or released a centre
            made_for = load_picture(path)
            fits = made_for is not None and not camera.mismatch(made_for, picture)
            dials, report = self._calibrate(
                config,
                self.frames_dir,
                max_frames=MAX_CALIBRATION_FRAMES,
                pivot_overrides=overrides,
                progress=self._progress,
                previous=load_previous(path) if fits else None,
            )
            if camera.picture(self._get_config()) != picture:
                raise CalibrationError("the reference image, the rotation or the lens changed meanwhile")
            worse = None if decided else fits_worse(report)
            if worse:
                raise CalibrationError(worse)
            if dropped:
                report["dropped_centres"] = dropped
            save_calibration(path, dials, report, pivot_overrides=overrides, picture=picture)
        except Exception as e:  # CalibrationError, ValueError (path), I/O: the old calibration stays
            logger.warning(f"Arrow calibration failed: {e}")
            with self._lock:
                self._state["job"].update(state="failed", finished_at=self._now_iso(), message=str(e))
                self._save()
            return
        with self._lock:
            self._state["pending_overrides"] = {}
            self._state["job"].update(state="done", finished_at=self._now_iso(), message=None)
            self._save()
        logger.info(f"Arrow calibration written to {path}")
        if self._on_calibrated:
            try:
                self._on_calibrated(self._get_config())  # live config: it may have changed during the job
            except Exception as e:
                logger.error(f"Reload after calibration failed: {e}")

    # --- manual pivots ----------------------------------------------------------------------------

    def _check_roi_id(self, roi_id: str) -> dict:
        rois = analog_rois_from_config(self._get_config()) or {}
        if not ROI_ID_RE.match(roi_id) or roi_id not in rois:
            raise SessionError(f"unknown analog ROI {roi_id!r}")
        return rois[roi_id]

    def set_pivot_override(self, roi_id: str, x: float, y: float) -> None:
        """Set a manual needle pivot (crop px) for a dial and recalibrate."""
        roi = self._check_roi_id(roi_id)
        with self._lock:
            self._check_can_run()
            self._state["pending_overrides"][roi_id] = {
                "pivot": [float(x), float(y)],
                "roi": dict(roi),
                "picture": get_camera_position().picture(self._get_config())._asdict(),
            }
            self._save()
        self.run()

    def clear_pivot_override(self, roi_id: str) -> None:
        """Back to the automatic pivot for a dial and recalibrate."""
        self._check_roi_id(roi_id)
        with self._lock:
            self._check_can_run()
            self._state["pending_overrides"][roi_id] = None
            self._save()
        self.run()

    @property
    def pending_overrides(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._state["pending_overrides"])

    def status(self) -> dict:
        with self._lock:
            st = copy.deepcopy(self._state)
            # The clock of the browser can be off, so the page does not calculate this itself
            running = st["collecting"] and st["started_at"]
            st["elapsed_seconds"] = max(0, int(self._elapsed().total_seconds())) if running else None
        st["frames_on_disk"] = self.frames_on_disk()
        st["min_frames"] = MIN_FRAMES
        st["frames_usable"] = self.frames_usable
        return st
