"""Labels the dials in the archived camera images by the calibration, for the training.

Nobody looks at these labels, so a dial that contradicts the next faster one is left out. The images carry a mark with
the time of the calibration in their name. Only files with exactly this mark are counted or deleted here.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
import time
from bisect import bisect_left
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from .calibrated_arrows import CalibratedArrowDetector, analog_rois_from_config, calibration_path
from .camera_position import QUESTION_OPEN, CameraPosition, get_camera_position
from .data_collector import MIN_FREE_BYTES, lacks_space
from .image_filter import SeenImages, dial_class, picture
from .image_pipeline import ImagePipeline
from .job_guard import JobRefused
from .json_files import cause
from .label_files import save_image
from .position_utils import get_position_ids

logger = logging.getLogger(__name__)

MAX_FRAMES = 2000  # per run; aligning one costs about a second of processor time
MAX_CONTRADICTION = 0.1  # of a dial to the next faster one, in units of the slower dial
MISFIT_FRAMES = 20  # compared images from which on a calibration can be called wrong
READING_POLL_S = 0.05

_MARK = re.compile(r"_by=calibration-\d{8}T\d{6}")
_MARKED = re.compile(r"analog_\d+_\d{20}_label=\d\.\d\d_by=calibration-(\d{8}T\d{6})\.jpg")
_SENT_BACK = "_was=calibration"
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_FRAME = re.compile(r"\d{6}_\d{6}\.jpg")

LABELLING_RUNS = "Dials are being labelled by the calibration. Stop that on the Training page, or wait until it is done"


# ----- Files -----


def without_mark(name: str) -> str:
    """The name of an image that belongs to the user, such as an uploaded one."""
    return _MARK.sub("", name)


def sent_back(name: str) -> str:
    """The name of an image that goes back to labelling. A person takes over, and a run does not add this view again."""
    return _MARK.sub(_SENT_BACK, name)


def _arrows(training: Path) -> Path:
    return training / "arrows" / "ground_truth"


def marked_images(training: Path) -> Iterator[tuple[Path, str]]:
    """Images labelled by the calibration, with its time. Folders that are links are left alone."""
    try:
        folders = sorted(p for p in _arrows(training).iterdir() if p.is_dir() and not p.is_symlink())
    except FileNotFoundError:
        return
    for folder in folders:
        for path in sorted(folder.iterdir()):
            match = _MARKED.fullmatch(path.name)
            if match and not path.is_symlink():
                yield path, match.group(1)


def _delete(paths: list[Path]) -> int:
    """Delete images and the class folders that are empty then."""
    deleted = 0
    for path in paths:
        try:
            path.unlink()
            deleted += 1
        except FileNotFoundError:
            pass
    for folder in {path.parent for path in paths}:
        try:
            folder.rmdir()
        except OSError:  # not empty
            pass
    return deleted


def delete_marked(training: Path) -> int:
    """Delete all images labelled by the calibration. Raises OSError if one cannot be deleted."""
    deleted = _delete([path for path, _ in marked_images(training)])
    logger.info(f"Deleted {deleted} dial images that were labelled by the calibration")
    return deleted


def archived_frames(config: dict) -> list[Path]:
    """The camera images in the archive, oldest first. Only names that the service gives them."""
    archive = Path((config.get("alignment") or {}).get("archive_dir", "/data/raw_archive"))
    frames = []
    try:
        days = sorted(e.name for e in os.scandir(archive) if _DAY.fullmatch(e.name) and e.is_dir())
    except (FileNotFoundError, NotADirectoryError):
        return []
    for day in days:
        try:
            frames += [archive / day / name for name in sorted(os.listdir(archive / day)) if _FRAME.fullmatch(name)]
        except FileNotFoundError:  # deleted by its age in the meantime
            continue
    return frames


def archive_time(frame: Path) -> datetime:
    """When an archived image was taken. Its name carries the local time."""
    return datetime.strptime(f"{frame.parent.name} {frame.stem}", "%Y-%m-%d %H%M%S_%f").astimezone()


def frames_since_move(config: dict, camera: CameraPosition | None = None) -> tuple[list[Path], int]:
    """Archived images that show the present camera position, and the number of earlier ones."""
    frames, since = archived_frames(config), (camera or get_camera_position()).since
    if since is None:
        return frames, 0
    earlier = bisect_left(frames, since, key=archive_time)  # oldest first; an archive can hold 100000 and more
    return frames[earlier:], earlier


def spread(frames: list[Path], limit: int = MAX_FRAMES) -> list[Path]:
    """At most ``limit`` frames, evenly over the whole time."""
    if len(frames) <= limit:
        return frames
    return [frames[int(round(i))] for i in np.linspace(0, len(frames) - 1, limit)]


def calibration_time(config: dict) -> str | None:
    """When the current calibration was made, as it stands in the names. None without a usable one."""
    try:
        created = datetime.fromisoformat(json.loads(calibration_path(config).read_text())["created_at"])
        return created.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S")
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None


# ----- Reading a frame -----


def contradicts(slower: float, faster: float) -> bool:
    """Whether the fraction of a dial does not fit the position of the next faster one."""
    distance = abs((10 * (slower % 1) - faster + 5) % 10 - 5) / 10
    return round(distance, 6) > MAX_CONTRADICTION


def judge(values: dict[str, float | None], dials: list[str]) -> tuple[dict[str, float], dict[str, bool]]:
    """What can be labelled, and for each dial that could be compared whether it contradicts the next faster one.

    ``dials`` go from the slowest to the fastest. The fastest has no faster one: it is left out if the next slower one
    contradicts it, which shows only large errors. ``None`` is a dial that could not be read.
    """
    compared = {
        slower: contradicts(values[slower], values[faster])
        for slower, faster in zip(dials, dials[1:])
        if values[slower] is not None and values[faster] is not None
    }
    good = {dial: values[dial] for dial in dials[:-1] if compared.get(dial) is False}
    fastest = dials[-1]
    if values[fastest] is not None and not (len(dials) > 1 and compared.get(dials[-2], False)):
        good[fastest] = values[fastest]
    return good, compared


_OUTDATED_TEXTS = {
    "moved": "The camera was moved after the calibration. Calibrate the dials again first",
    "shifted": "The picture has shifted since the calibration. Calibrate the dials again first",
    "settings": "Rotation, lens or tilt were changed after the calibration. Calibrate the dials again first",
}


class DialReader:
    """Reads the dials of archived frames with one state of the config and the calibration."""

    def __init__(self, config: dict):
        """Raises JobRefused if no dial can be read."""
        if (config.get("images") or {}).get("process_separate", False):
            raise JobRefused(
                "The images are fetched one by one. Archived images and a calibration need whole images", 409
            )
        camera = get_camera_position()
        self.picture = camera.picture(config)
        if camera.question:
            raise NotCalibrated(QUESTION_OPEN, 409)
        self.time = calibration_time(config)
        self._detector = CalibratedArrowDetector.from_config(config) if self.time else None
        self.dials = get_position_ids(config)[1]
        known = analog_rois_from_config(config) or {}
        self.calibrated = (
            [d for d in self.dials if d in known and d in self._detector.calibrated_ids] if self.time else []
        )
        if not self.calibrated:
            outdated = self.time and self._detector.has_dials and self._detector.outdated_for(self.picture)
            raise NotCalibrated(_OUTDATED_TEXTS.get(outdated, "The dials are not calibrated. Calibrate them first"), 409)
        self._needed = config["inference"]["confidence_threshold"]
        detection = {**config["detection"], "digits": {"count": 0, "rois": []}}
        self._pipeline = ImagePipeline({**config, "detection": detection})

    def read(self, frame: bytes) -> tuple[dict[str, bytes], dict[str, float | None]] | None:
        """Pictures and values of the dials, None if the frame cannot be aligned. Raises ValueError if it is broken."""
        crops, alignment = self._pipeline.process_whole_image(frame)
        if not alignment.success or not crops:
            return None
        values: dict[str, float | None] = dict.fromkeys(self.dials)
        for dial in self.calibrated:
            if dial in crops:
                result = self._detector.predict_from_bytes(crops[dial][0], image_id=dial)
                # Without "value" the dial was read without its calibration
                if dial not in self._detector.no_needle_ids and result["confidence"] >= self._needed:
                    values[dial] = result.get("value")
        return {dial: image for dial, (image, _) in crops.items()}, values


class NotCalibrated(JobRefused):
    """The user has to calibrate first."""


# ----- Job -----


class ArchiveLabels:
    """One run or deletion at a time. All methods can be called from any thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: str | None = None  # "run" or "delete"
        self._stop = threading.Event()
        self._state: dict = {"done": 0, "total": 0, "result": None}

    @property
    def active(self) -> bool:
        return self._active is not None

    def refuse_others(self) -> None:
        """Raise JobRefused while labelled images come or go. For whatever reads all of them or calibrates."""
        if self.active:
            raise JobRefused(LABELLING_RUNS, 409)

    def reserve(self, action: str) -> None:
        """Take the only place, or raise JobRefused. Does not block, so nothing can slip in after a check."""
        with self._lock:
            if self._active:
                raise JobRefused(LABELLING_RUNS, 409)
            self._active = action
            self._stop.clear()
            self._state = {"done": 0, "total": 0, "result": None}

    def release(self) -> None:
        with self._lock:
            self._active = None

    @contextmanager
    def reserved(self, action: str) -> Iterator[None]:
        self.reserve(action)
        try:
            yield
        finally:
            self.release()

    def stop(self) -> bool:
        """Ask the run to end after the current image. Returns whether there is one."""
        with self._lock:
            if self._active == "run":
                self._stop.set()
            return self._active == "run"

    def status(self) -> dict:
        with self._lock:
            return {
                **copy.deepcopy(self._state),
                "running": self._active == "run",
                "stopping": self._active == "run" and self._stop.is_set(),
            }

    def start(self, config: dict, training: Path, busy: Callable[[], bool]) -> None:
        """Check everything and start the thread; blocks for the check. The place must be reserved.

        ``busy`` says whether a reading or a calibration is at work; the run waits for its end.

        Raises:
            JobRefused: Nothing was started or changed, and the place is free again.
        """
        try:
            config = copy.deepcopy(config)
            reader = DialReader(config)
            usable, earlier = frames_since_move(config)
            frames = spread(usable)
            if not frames and earlier:
                raise JobRefused("All archived images are from before the camera was moved", 409)
            if not frames:
                raise JobRefused("There are no archived images", 409)
            if lacks_space(training):
                raise JobRefused(f"Less than {MIN_FREE_BYTES // 10**9} GB is free for training images", 409)
            with self._lock:
                self._state["total"] = len(frames)
            thread = threading.Thread(
                target=self._thread, args=(config, reader, frames, training, busy), name="archive-labels", daemon=True
            )
            thread.start()
        except BaseException:
            self.release()
            raise

    def _thread(self, config: dict, reader: DialReader, frames: list[Path], training: Path, busy) -> None:
        result = {
            "state": "done",
            "problem": None,
            "added": 0,
            "replaced": 0,
            "skipped": 0,  # broken, gone or not aligned
            "dials": {d: {"added": 0, "read": 0, "left_out": 0, "compared": 0, "contradicts": 0} for d in reader.dials},
            "calibrated": reader.calibrated,
        }
        try:
            self._run(config, reader, frames, training, busy, result)
        except Exception as e:
            result.update(state="failed", problem=cause(e))
            logger.error(f"Labelling by the calibration ended early: {cause(e)}")
        for counts in result["dials"].values():
            counts["misfit"] = counts["compared"] >= MISFIT_FRAMES and counts["contradicts"] * 2 > counts["compared"]
        logger.info(f"Labelling by the calibration: {result['state']}, {result['added']} dial images added")
        with self._lock:
            self._state["result"] = result
            self._active = None

    def _wait_while(self, busy: Callable[[], bool]) -> None:
        while busy() and not self._stop.wait(READING_POLL_S):
            pass

    def _run(self, config: dict, reader: DialReader, frames: list[Path], training: Path, busy, result: dict) -> None:
        outdated = [path for path, made in marked_images(training) if made != reader.time]
        replaced = {path.name for path in outdated}
        seen = SeenImages()
        seen.add_labelled(training, "arrows", leave_out=replaced)
        for path in (training / "arrows" / "input").glob(f"*{_SENT_BACK}*.jpg"):
            seen.add_file("arrows", path)
        for number, frame in enumerate(frames, start=1):
            self._wait_while(busy)
            if self._stop.is_set():
                result["state"] = "stopped"
                return
            if calibration_time(config) != reader.time:
                raise RuntimeError("The dials were calibrated again in the meantime. Start again")
            if get_camera_position().picture(config) != reader.picture:
                raise RuntimeError("The reference image shows another view now. Check the dials, then start again")
            started = time.monotonic()
            try:
                read = reader.read(frame.read_bytes())
            except (OSError, ValueError, cv2.error):  # deleted by its age, or broken
                read = None
            if read is None:
                result["skipped"] += 1
            else:
                images, values = read
                good = self._count(values, reader, result)
                if good and outdated:  # not before: a run that reads nothing must not delete anything
                    result["replaced"], outdated = _delete(outdated), []
                for dial, value in good.items():
                    if self._save(training, seen, frame, dial, value, images[dial], reader.time):
                        result["dials"][dial]["added"] += 1
                        result["added"] += 1
            with self._lock:
                self._state["done"] = number
            self._stop.wait(time.monotonic() - started)  # leaves half of the time to the others

    @staticmethod
    def _count(values: dict[str, float | None], reader: DialReader, result: dict) -> dict[str, float]:
        good, compared = judge(values, reader.dials)
        for dial, counts in result["dials"].items():
            counts["read"] += 1
            counts["left_out"] += dial not in good
            counts["compared"] += dial in compared
            counts["contradicts"] += compared.get(dial, False)
        return good

    @staticmethod
    def _save(training: Path, seen: SeenImages, frame: Path, dial: str, value: float, image: bytes, made: str) -> bool:
        """Save a view unless there is a labelled image of it."""
        from .app import safe_subpath  # app.py imports the routes, and they import this module

        reading = f"{round(value, 2) % 10:.2f}"
        view = picture(image)
        if seen.contains("arrows", dial, reading, view):
            return False
        if lacks_space(training):
            raise RuntimeError(f"Less than {MIN_FREE_BYTES // 10**9} GB is free")
        taken = frame.parent.name.replace("-", "") + frame.stem.replace("_", "")
        name = f"{dial}_{taken}_label={reading}_by=calibration-{made}.jpg"
        # Also refuses a class folder that is a link to somewhere else
        save_image(safe_subpath(_arrows(training), dial_class(reading), name), image)
        seen.add("arrows", dial, reading, view)
        return True


_archive_labels = ArchiveLabels()


def get_archive_labels() -> ArchiveLabels:
    """The process-wide job."""
    return _archive_labels
