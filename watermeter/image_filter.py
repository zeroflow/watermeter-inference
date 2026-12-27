"""Which training images are duplicates: same digit or dial, same reading, and a small picture that looks the same.

File names tell where an image comes from: ``<position>_<time>[_label=<reading>][...].jpg``. Images with other names,
such as uploads, are never compared with new ones. Nothing here fails because of a strange name or a broken file.
"""

import logging
import math
import os
import re
import statistics
import threading
from collections.abc import Collection
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)

SIZE = 16  # grey values per side of the small picture
CONTRAST = 40.0  # every picture gets this deviation
ALIKE = 3.0  # mean difference; a digit that moved by 5 % of the image height has more than 10
SAME_DIAL_VALUE = 0.05

_NAME = re.compile(r"^(.+?)_(?:\d{14}(?:\d{6})?|\d{8}_\d{6})(?:_.*)?$", re.DOTALL)
_READING = re.compile(r"_label=([^_.]+(?:\.\d+)?)")
_EXACT = re.compile(r"^\d\.\d{2,}$")


# ----- Names and readings -----


def dial_class(reading: str) -> str:
    """Class of a dial reading, cut off to a tenth: "3.47" is "3.4". Discrete models need that. Other text stays."""
    try:
        value = float(reading)
    except (TypeError, ValueError):
        return reading
    if not math.isfinite(value):
        return reading
    return f"{(math.floor(value * 10 + 1e-6) % 100) / 10:.1f}"


def exact_value(reading: str | None) -> float | None:
    """The value of a dial reading that has at least two decimals. One decimal can be a class or rounded."""
    return float(reading) if reading and _EXACT.match(reading) else None


def name_reading(model_type: str, predicted: str) -> str:
    """The reading as it stands in the name of a collected image."""
    if model_type != "arrows" or exact_value(predicted) is not None:
        return predicted
    return dial_class(predicted)


def parse_name(name: str) -> tuple[str | None, str | None]:
    """Position and reading of an image, None for what the name does not say."""
    stem = Path(name).stem
    position, reading = _NAME.match(stem), _READING.search(stem)
    return position and position.group(1), reading and reading.group(1)


def labelled_dial_value(image: Path) -> float:
    """Dial value of a labelled image: the exact reading if it belongs to the class folder, otherwise the folder.

    Raises ValueError if the folder is no number.
    """
    folder = float(image.parent.name)
    for reading in _READING.findall(image.stem):
        value = exact_value(reading)
        if value is not None and dial_class(reading) == f"{folder:.1f}":
            return value
    return folder


def _same_reading(model_type: str, a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return model_type == "digits"  # the picture of a digit is enough, that of a dial is not
    if model_type != "arrows":
        return a == b
    x, y = exact_value(a), exact_value(b)
    if x is None or y is None:
        return dial_class(a) == dial_class(b)
    return round(abs((x - y + 5) % 10 - 5), 4) < SAME_DIAL_VALUE


# ----- Pictures -----


def picture(image: bytes) -> np.ndarray | None:
    """The small picture of an image, None if it cannot be decoded."""
    try:
        grey = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_GRAYSCALE)
        if grey is None:
            return None
        small = cv2.resize(grey, (SIZE, SIZE), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    except (cv2.error, ValueError):  # cv2.error also for an empty file
        return None
    return (small - small.mean()) / (small.std() + 1e-6) * CONTRAST


def _read_picture(path: Path) -> np.ndarray | None:
    try:
        return picture(path.read_bytes())
    except OSError:  # labelled or deleted in the meantime, or not readable
        return None


def _any_alike(new: np.ndarray, others: list[np.ndarray]) -> bool:
    return bool(others) and float(np.abs(np.stack(others) - new).mean(axis=1).min()) <= ALIKE


def _images(folder: Path) -> list[Path]:
    """The images of a folder by name, without the pictures of the next dial. Empty if it cannot be read."""
    try:
        with os.scandir(folder) as entries:
            names = [e.name for e in entries if e.name.endswith(".jpg") and not e.name.endswith("_next.jpg")]
    except FileNotFoundError:
        return []
    except OSError as e:
        logger.warning(f"Training images in {folder} are not compared with new ones: {e.strerror}")
        return []
    return [folder / name for name in sorted(names) if not name.startswith(".")]


def _classes(ground_truth: Path) -> list[Path]:
    try:
        return sorted(p for p in ground_truth.iterdir() if p.is_dir())
    except FileNotFoundError:
        return []
    except OSError as e:
        logger.warning(f"Labelled images in {ground_truth} are not compared: {e.strerror}")
        return []


class SeenImages:
    """The views of the meter of which there is an image. An entry stays when its image is labelled or deleted."""

    def __init__(self):
        self._lock = threading.Lock()
        self._views: dict[tuple[str, str], list[tuple[str | None, np.ndarray]]] = {}

    def add(self, model_type: str, position: str, reading: str | None, view: np.ndarray | None) -> None:
        if view is not None:
            with self._lock:
                self._views.setdefault((model_type, position), []).append((reading, view))

    def contains(self, model_type: str, position: str, reading: str | None, view: np.ndarray | None) -> bool:
        if view is None:
            return False
        with self._lock:
            known = list(self._views.get((model_type, position), ()))
        return _any_alike(view, [v for r, v in known if _same_reading(model_type, r, reading)])

    def add_file(self, model_type: str, path: Path, folder_class: str | None = None) -> None:
        """Add a stored image, if its name says of which position it is."""
        position, reading = parse_name(path.name)
        if position is not None:
            self.add(model_type, position, reading or folder_class, _read_picture(path))

    def add_labelled(self, folder: Path, model_type: str, leave_out: Collection[str] = ()) -> None:
        """Add all labelled images except those with a name in ``leave_out``."""
        for class_dir in _classes(folder / model_type / "ground_truth"):
            for path in _images(class_dir):
                if path.name not in leave_out:
                    self.add_file(model_type, path, class_dir.name)


class StoredImages(SeenImages):
    """All training images in a folder. They are read in a thread of their own, because that can take minutes."""

    def __init__(self, folder: Path, labelled: bool = True):
        super().__init__()
        self._folder, self._labelled = folder, labelled
        self._complete = threading.Event()
        threading.Thread(target=self._read, name="training-images", daemon=True).start()

    def _read(self) -> None:
        try:
            for model_type in ("digits", "arrows"):
                for path in _images(self._folder / model_type / "input"):
                    self.add_file(model_type, path)
                if self._labelled:
                    self.add_labelled(self._folder, model_type)
            count = sum(len(views) for views in self._views.values())
            logger.info(f"New training images are compared with {count} stored ones")
        except Exception as e:  # some images may be collected twice then, which is better than none
            logger.warning(f"Not all training images are compared with new ones: {e}")
        finally:
            self._complete.set()

    def complete(self, timeout: float) -> bool:
        """Wait up to ``timeout`` seconds until all images are known."""
        return self._complete.wait(timeout)


# ----- Deleting duplicates (these block: call them in a thread) -----


def delete_waiting_duplicates(folder: Path, model_type: str, labelled: bool = True) -> dict[str, int]:
    """Delete images in ``input`` that are duplicates of an older or, if ``labelled``, of a labelled one."""
    seen = SeenImages()
    if labelled:
        seen.add_labelled(folder, model_type)
    counts = {"kept": 0, "removed": 0, "errors": 0}
    for path in _images(folder / model_type / "input"):
        try:
            view = picture(path.read_bytes())
            if view is None:
                counts["errors"] += 1
                continue
            position, reading = parse_name(path.name)
            if position is not None and seen.contains(model_type, position, reading, view):
                path.unlink()
                path.with_name(f"{path.stem}_next.jpg").unlink(missing_ok=True)
                counts["removed"] += 1
                continue
            if position is not None:
                seen.add(model_type, position, reading, view)
            counts["kept"] += 1
        except FileNotFoundError:  # labelled in the meantime
            continue
        except OSError as e:
            logger.warning(f"Could not check or delete {path.name}: {e.strerror}")
            counts["errors"] += 1
    logger.info(f"Duplicates of waiting {model_type}: {counts}")
    return counts


def _duplicates_in_class(class_dir: Path, names: list[str]) -> list[str]:
    """Images that look the same as another one of the class that stays."""
    kept, duplicates = np.empty((len(names), SIZE * SIZE), np.float32), []
    count = 0
    for name in names:
        view = _read_picture(class_dir / name)
        if view is None:
            continue
        if count and float(np.abs(kept[:count] - view).mean(axis=1).min()) <= ALIKE:
            duplicates.append(name)
        else:
            kept[count] = view
            count += 1
    return duplicates


def compute_prune_preview(gt_base: Path) -> dict:
    """What pruning would delete: near-duplicates within a class, but no class gets below the median class size."""
    images = {class_dir: [p.name for p in _images(class_dir)] for class_dir in _classes(gt_base)}
    median = int(statistics.median(len(names) for names in images.values())) if images else 0
    classes = {}
    for class_dir, names in images.items():
        allowed = max(0, len(names) - median)
        candidates = _duplicates_in_class(class_dir, names)[:allowed] if allowed else []
        classes[class_dir.name] = {
            "before": len(names),
            "after": len(names) - len(candidates),
            "removable": len(candidates),
            "candidates": candidates,
        }
    before = sum(c["before"] for c in classes.values())
    removable = sum(c["removable"] for c in classes.values())
    return {
        "median_class_size": median,
        "total_before": before,
        "total_after": before - removable,
        "total_removable": removable,
        "classes": classes,
    }


def confirm_prune(gt_base: Path, preview: dict) -> dict:
    """Delete the files of a preview. A file that is gone counts as an error."""
    base, classes = gt_base.resolve(), {}
    for class_name, info in preview.get("classes", {}).items():
        if ".." in class_name or "/" in class_name or "\\" in class_name:
            logger.warning(f"Invalid class name blocked: {class_name}")
            continue
        deleted = errors = 0
        for name in info.get("candidates", []):
            path = gt_base / class_name / name
            try:
                if not path.resolve().is_relative_to(base):
                    raise ValueError("outside of the labelled images")
                path.unlink()
                deleted += 1
            except (OSError, ValueError) as e:
                logger.warning(f"Failed to delete {path}: {e}")
                errors += 1
        classes[class_name] = {"deleted": deleted, "errors": errors}
    result = {
        "total_deleted": sum(c["deleted"] for c in classes.values()),
        "total_errors": sum(c["errors"] for c in classes.values()),
        "classes": classes,
    }
    logger.info(f"Pruned {gt_base}: {result['total_deleted']} deleted, {result['total_errors']} errors")
    return result
