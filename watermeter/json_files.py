"""JSON files under /data and of the models: written as a whole or not at all, and put aside if they are damaged."""

import contextlib
import json
import logging
import math
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)


def cause(error: Exception) -> str:
    """Short text for people, without the path."""
    return (isinstance(error, OSError) and error.strerror) or str(error) or type(error).__name__


def is_number(value: object, minimum: float = -math.inf) -> bool:
    """A finite number that can be used for calculations; JSON also allows NaN and any number of digits."""
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and minimum <= float(value) < math.inf
    except OverflowError:
        return False


def read_json(path: Path) -> dict:
    """The JSON object in the file. Raises OSError if there is no readable file, ValueError if it is damaged."""
    content = path.read_bytes()
    try:
        data = json.loads(content.decode("utf-8"))
    except RecursionError as e:
        raise ValueError("nested too deeply") from e
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def damaged_copy(path: Path) -> Path:
    return path.with_name(path.name + ".damaged")


def keep_aside(path: Path) -> str:
    """Rename a damaged file, replacing an older copy. Never raises; returns what happened, for the log."""
    try:
        os.replace(path, damaged_copy(path))
        return f"kept as {damaged_copy(path).name}"
    except OSError as e:
        return f"it could not be moved aside: {cause(e)}"


def load_statistics(path: Path, check: Callable[[dict], None]) -> dict:
    """The content of a file that nothing important depends on; empty if there is none that can be used.

    ``check`` raises ValueError if the structure is another one. The file then counts as damaged as a whole.
    """
    try:
        data = read_json(path)
        check(data)
        return data
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError as e:  # the file can be fine, so it is not renamed
        logger.warning(f"{path.name} cannot be read, its statistics start again: {cause(e)}")
    except ValueError as e:
        logger.warning(f"{path.name} is damaged ({e}), its statistics start again; {keep_aside(path)}")
    return {}


def write_json(path: Path, data: dict, *, shared: bool = False) -> None:
    """Replace the file, or raise and leave the old one as it is. Creates the directory if it is missing.

    Only the owner can read it, unless it is ``shared``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        if shared:
            with contextlib.suppress(OSError):  # some network drives have no rights to set
                os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def try_directory(directory: Path) -> None:
    """Raise if no file can be stored there. Creates the directory if it is missing, and leaves nothing behind."""
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".tmp") as f:
        f.write(b"\0" * 4096)  # an empty file needs no space


def delete(path: Path) -> None:
    """Delete the file. No error if there is none, also on a read-only disk, where unlink() would raise."""
    try:
        path.lstat()
    except FileNotFoundError:
        return
    path.unlink()
