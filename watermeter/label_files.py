"""File work of the labelling page: next image, label, delete and undo.

``<type>/input`` holds the images to label, ``<type>/ground_truth/<class>`` the labelled ones. ``<type>/undo`` holds
what the last step took away for good: a deleted image or the helper image of a labelled dial. No other code reads
``undo``. No move here overwrites a file, and a step that fails is taken back completely.

All functions block; call them through ``asyncio.to_thread``.
"""

import errno
import hashlib
import logging
import os
import random
import shutil
import threading
from collections.abc import Iterable
from pathlib import Path

logger = logging.getLogger(__name__)

MODEL_TYPES = ("digits", "arrows")
DIGIT_LABELS = (*(str(i) for i in range(10)), "NAN")
MAX_EXCLUDED = 50

# One step at a time; other writers (uploads, captures) are covered by the exclusive moves
_lock = threading.Lock()


class InvalidRequest(ValueError):
    """The type, file name or label cannot be used."""


class ImageNotFound(LookupError):
    """The image is not among the unlabelled ones."""


class UndoConflict(RuntimeError):
    """The files of the step were changed in the meantime."""


def label_folder(model_type: str, label: str) -> str:
    """Name of the class folder of a label."""
    if model_type == "digits":
        if label not in DIGIT_LABELS:
            raise InvalidRequest(f"Invalid label for digits: {label}. Must be 0-9 or NAN")
        return label
    for parse in (float, lambda text: int(text) / 10):  # "1.2", or the old whole-number format "12"
        try:
            value = parse(label)
        except ValueError:
            continue
        if 0.0 <= value <= 9.9:
            return f"{abs(value):.1f}"
    raise InvalidRequest(f"Invalid label for arrows: {label}. Must be 0.0-9.9 (e.g., 1.2, 6.9)")


def _check_type(model_type: str) -> None:
    if model_type not in MODEL_TYPES:
        raise InvalidRequest(f"Invalid model type: {model_type}")


def _file(root: Path, *folders: str, name: str) -> Path:
    """Path of an image inside ``folders``. Only plain .jpg names, and no link that leads elsewhere."""
    from .app import safe_subpath  # app.py imports the routes, and they import this module

    if "/" in name or "\\" in name or "\0" in name or name.startswith(".") or Path(name).suffix != ".jpg":
        raise InvalidRequest("Invalid file name")
    try:
        folder, path = safe_subpath(root, *folders), safe_subpath(root, *folders, name)
    except ValueError:
        raise InvalidRequest("Invalid file name") from None
    if path != folder / name:
        raise InvalidRequest("Invalid file name")
    return path


def _helper_of(image: Path) -> Path:
    """The picture of the next smaller dial that is stored beside a dial image."""
    return image.with_name(f"{image.stem}_next.jpg")


def save_image(image: Path, data: bytes, helper: bytes | None = None) -> None:
    """Store a new image, with the picture of the next smaller dial if there is one: as a whole or not at all."""
    image.parent.mkdir(parents=True, exist_ok=True)
    if helper:  # first, so that the labelling page never shows the image without it
        _write(_helper_of(image), helper)
    try:
        _write(image, data)
    except BaseException:
        if helper:
            _remove(_helper_of(image))
        raise


def _write(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.tmp")  # not found as an image
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    except BaseException:
        _remove(temporary)
        raise


def _remove(path: Path) -> None:
    """After an error, which is the one to report."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _digest(image: Path, helper: Path | None) -> str:
    digest = hashlib.sha256()
    for path in filter(None, (image, helper)):
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


# ----- Moves -----


def _reserve(path: Path) -> None:
    """Create the empty file ``path``, or raise FileExistsError. Unlike a check this leaves no gap."""
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))


def _move(source: Path, target: Path) -> None:
    """Move a file. Raises FileExistsError if there is a target; a failed move leaves the source in place."""
    _reserve(target)
    try:
        try:
            os.replace(source, target)
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise
            shutil.copy2(source, target)
            source.unlink()
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def _move_beside(source: Path, folder: Path, name: str) -> Path:
    """Move a file into ``folder``; a taken name gets a number: ``a.jpg``, ``a_1.jpg``, ``a_2.jpg``."""
    stem, suffix = Path(name).stem, Path(name).suffix
    number, target = 0, folder / name
    while True:
        try:
            _move(source, target)
            return target
        except FileExistsError:
            number += 1
            target = folder / f"{stem}_{number}{suffix}"


def _take_back(moves: list[tuple[Path, Path]]) -> None:
    for source, target in reversed(moves):
        try:
            _move(target, source)
        except OSError as e:
            logger.error(f"Could not move {target} back to {source}: {e}")


def _remove_if_empty(folder: Path) -> None:
    """Remove a class folder without images: training on classes fails when one is empty."""
    try:
        if {p.name for p in folder.iterdir()} <= {".hashes.json"}:
            (folder / ".hashes.json").unlink(missing_ok=True)
            folder.rmdir()
    except OSError as e:
        logger.warning(f"Could not remove the empty class folder {folder}: {e}")


def _empty_undo(root: Path, keep: set[Path]) -> None:
    """Make every older step final."""
    for model_type in MODEL_TYPES:
        for path in (root / model_type / "undo").glob("*.jpg"):
            if path.resolve() not in keep:
                try:
                    path.unlink()
                except OSError as e:
                    logger.warning(f"Could not delete {path}: {e}")


# ----- Steps -----


def _step(root: Path, model_type: str, name: str, label: str | None) -> dict:
    """Label (``label`` given) or delete an unlabelled image and return what ``undo`` needs."""
    from .app import safe_subpath

    _check_type(model_type)
    with _lock:
        source = _file(root, model_type, "input", name=name)
        if not source.is_file():
            raise ImageNotFound(f"Image not found: {name}")
        folder_name = None if label is None else label_folder(model_type, label)
        helper = _helper_of(source)
        helper = helper if helper.is_file() else None
        digest = _digest(source, helper)

        undo_dir = safe_subpath(root, model_type, "undo")
        image_dir = undo_dir if folder_name is None else safe_subpath(root, model_type, "ground_truth", folder_name)
        for folder in {image_dir, undo_dir}:
            folder.mkdir(parents=True, exist_ok=True)

        moves: list[tuple[Path, Path]] = []
        try:
            moves.append((source, _move_beside(source, image_dir, name)))
            if helper:
                moves.append((helper, _move_beside(helper, undo_dir, helper.name)))
        except BaseException:
            _take_back(moves)
            if folder_name is not None:
                _remove_if_empty(image_dir)
            raise
        _empty_undo(root, keep={target for _, target in moves})
        logger.info(f"Image {source} {'deleted' if label is None else 'labelled'}: now {moves[0][1]}")
        return {
            "type": model_type,
            "name": name,
            "stored": moves[0][1].name,
            "label": folder_name,
            "helper": moves[1][1].name if helper else None,
            "digest": digest,
        }


def label_image(root: Path, model_type: str, name: str, label: str) -> dict:
    """Move an unlabelled image to its class."""
    return _step(root, model_type, name, label)


def delete_image(root: Path, model_type: str, name: str) -> dict:
    """Move an unusable image out of the way, until the next step deletes it for good."""
    return _step(root, model_type, name, None)


def undo(root: Path, step: dict) -> None:
    """Take the last step back, or raise UndoConflict and change nothing."""
    model_type, name, label = step["type"], step["name"], step["label"]
    _check_type(model_type)
    if label is not None and label_folder(model_type, label) != label:
        raise InvalidRequest("Invalid label")
    with _lock:
        folders = ("undo",) if label is None else ("ground_truth", label)
        stored = _file(root, model_type, *folders, name=step["stored"])
        target = _file(root, model_type, "input", name=name)
        helper = _file(root, model_type, "undo", name=step["helper"]) if step["helper"] is not None else None
        pairs = [(stored, target)] + ([(helper, _helper_of(target))] if helper else [])

        moves: list[tuple[Path, Path]] = []
        try:
            if any(os.path.lexists(t) for _, t in pairs) or _digest(stored, helper) != step["digest"]:
                raise UndoConflict("changed")
            target.parent.mkdir(parents=True, exist_ok=True)
            for source, destination in pairs:
                _move(source, destination)
                moves.append((source, destination))
        except BaseException as e:
            _take_back(moves)
            if isinstance(e, (UndoConflict, FileNotFoundError, FileExistsError, IsADirectoryError)):
                raise UndoConflict("The image was changed or removed in the meantime. Undo is not possible") from e
            raise
        if label is not None:
            _remove_if_empty(stored.parent)
        logger.info(f"Undone: {stored} is {target} again")


# ----- Next image -----


def next_image(
    root: Path, exclude: Iterable[str] = (), name: str | None = None, model_type: str | None = None
) -> tuple[str, str, bytes, bytes | None, dict[str, int]] | None:
    """The image to label next: type, name, image, helper image and the numbers of remaining images.

    Digits come before dials, in random order. The last ``MAX_EXCLUDED`` skipped images (``exclude``) come after all
    others, the one skipped first at the front. ``name`` asks for one image; ImageNotFound if it is gone.
    """
    if model_type is not None:
        _check_type(model_type)
    waiting = {
        t: [p for p in (root / t / "input").glob("*.jpg") if not p.name.endswith("_next.jpg")] for t in MODEL_TYPES
    }
    remaining = {t: len(paths) for t, paths in waiting.items()}

    if name is not None:
        types = [model_type] if model_type else MODEL_TYPES
        candidates = [(t, _file(root, t, "input", name=name)) for t in types]
    else:
        skipped = {n: i for i, n in enumerate(list(exclude)[-MAX_EXCLUDED:])}  # skipped again: the last time counts
        fresh, late = [], []
        for t, paths in waiting.items():
            random.shuffle(paths)
            fresh += [(t, p) for p in paths if p.name not in skipped]
            late += [(t, p) for p in paths if p.name in skipped]
        candidates = fresh + sorted(late, key=lambda item: skipped[item[1].name])

    for t, path in candidates:
        try:
            image = path.read_bytes()
        except FileNotFoundError:  # labelled or cleaned up since the listing
            continue
        try:
            helper = _helper_of(path).read_bytes()
        except FileNotFoundError:
            helper = None
        return t, path.name, image, helper, remaining
    if name is not None:
        raise ImageNotFound(f"Image not found: {name}")
    return None
