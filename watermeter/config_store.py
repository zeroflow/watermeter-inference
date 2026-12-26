"""Reads and writes the bytes of config.yaml. A crash or a full disk never leaves a broken file.

Only config_utils uses this module; everything else goes through config_utils.
"""

import errno
import hashlib
import hmac
import io
import logging
import os
import secrets
import shutil
import stat
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

# Held from loading the config to saving the changed one. Reentrant, so a caller can put more steps under it.
config_lock = threading.RLock()

# The file or its directory does not allow a replacement, for example a bind mount of the file itself.
# A full disk is not among them: writing in place would not help and only risks the old content.
_CANNOT_REPLACE = (errno.EBUSY, errno.EACCES, errno.EPERM, errno.EROFS, errno.EXDEV)

# First byte while a file is written in place. No YAML file can start with it.
_UNFINISHED = b"\0"

_OLD_DEFAULT = 0o644  # mode of a config.yaml from the first start of older versions

_version_key = secrets.token_bytes(32)


def _backup_path(target: Path) -> Path:
    return target.with_name(f".{target.name}.backup")


def _sync_directory(directory: Path) -> None:
    """Make a new or replaced name durable. Best effort: some file systems do not support it."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _tighten(target: Path) -> None:
    """Make the config private if everybody on the host can read it only by default.

    0644 is what the first start of older versions left behind, so it says nothing about what the owner wants. Every
    other mode, and a file with an access list, was set on purpose and stays. A file of another user is left alone:
    the app could lose access to it. Best effort, some file systems have no modes.
    """
    try:
        info = os.stat(target)
        if stat.S_IMODE(info.st_mode) != _OLD_DEFAULT or info.st_uid != os.geteuid() or _has_access_list(target):
            return
        os.chmod(target, 0o600)
        if not os.access(target, os.R_OK | os.W_OK):
            os.chmod(target, _OLD_DEFAULT)
        elif stat.S_IMODE(os.stat(target).st_mode) == 0o600:  # an SMB share can ignore the change without an error
            logger.warning(f"{target.name} can contain passwords: only its owner can read it from now on (mode 0600)")
    except OSError as e:
        logger.debug(f"The mode of {target.name} was not changed: {e.strerror}")


def _has_access_list(target: Path) -> bool:
    try:
        return "system.posix_acl_access" in os.listxattr(target)
    except OSError:  # the file system has none
        return False


def _create(path: Path, data: bytes, like: Path | None) -> None:
    """Write a new synced file with owner, mode and attributes of ``like``. Removes it again after an error."""
    path.unlink(missing_ok=True)  # left by a crash
    # The config holds passwords, so a new file is private, and a copy until it has the mode of the original
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        if like is not None:
            old, new = os.stat(like), os.fstat(fd)
            if (old.st_uid, old.st_gid) != (new.st_uid, new.st_gid):
                os.fchown(fd, old.st_uid, old.st_gid)
            try:
                shutil.copystat(like, path)
            except OSError as e:
                if e.errno not in (errno.ENOTSUP, errno.ENOSYS):  # a file system without modes: nothing to keep
                    raise
        rest = memoryview(data)
        while rest:
            rest = rest[os.write(fd, rest) :]
        os.fsync(fd)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    finally:
        os.close(fd)


def _overwrite(target: Path, data: bytes) -> None:
    """Write in place. Until the last step the file starts with NUL, so an interrupted write is recognised."""

    def put(content: bytes, offset: int) -> None:
        rest = memoryview(content)
        while rest:
            written = os.pwrite(fd, rest, offset)
            rest, offset = rest[written:], offset + written

    fd = os.open(target, os.O_WRONLY)
    try:
        put(_UNFINISHED, 0)
        os.fsync(fd)
        put(data[1:], 1)
        os.ftruncate(fd, len(data))
        os.fsync(fd)
        put(data[:1], 0)
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_in_place(target: Path, data: bytes, old: bytes) -> None:
    backup: Path | None = _backup_path(target)
    try:
        _create(backup, old, like=target)
        _sync_directory(target.parent)
    except OSError as e:
        if e.errno not in _CANNOT_REPLACE:
            raise
        backup = None
        logger.warning(f"The directory of {target.name} is not writable: the config is saved without a backup")
    try:
        _overwrite(target, data)
    except OSError:
        try:
            _overwrite(target, old)
        except OSError as e:
            kept = f"the previous config is in {backup.name}" if backup else "there is no backup"
            logger.error(f"{target.name} is damaged after a failed save, {kept}: {e.strerror}")
            raise
        _remove(backup)
        raise
    _remove(backup)


def _remove(backup: Path | None) -> None:
    if backup:
        try:
            backup.unlink(missing_ok=True)
        except OSError as e:  # the next read tries again; the config itself is complete
            logger.warning(f"Could not remove {backup.name}: {e.strerror}")


def _read(path: str | Path) -> tuple[bytes, int]:
    """Content and modification time, after undoing an interrupted write."""
    target = Path(os.path.realpath(path))
    with config_lock:
        with open(path, "rb") as f:
            data, modified = f.read(), os.fstat(f.fileno()).st_mtime_ns
        backup = _backup_path(target)
        if not backup.is_file():
            return data, modified
        if data and not data.startswith(_UNFINISHED):
            _remove(backup)  # the write was finished, or the file was replaced by hand
            return data, modified
        old = backup.read_bytes()
        logger.warning(f"Saving {target.name} was interrupted: the previous config is restored")
        try:
            _overwrite(target, old)
        except OSError as e:
            logger.error(f"Could not restore {target.name}: {e.strerror}")
        else:
            _remove(backup)
        return old, os.stat(target).st_mtime_ns


def read_text(path: str | Path) -> str:
    return _decode(_read(path)[0])


def _decode(data: bytes) -> str:
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read()  # also translates Windows line ends


def _version(data: bytes, modified: int) -> str:
    """Opaque: a plain hash would let a client that knows the rest of the file guess a password offline.

    With the modification time every save has its own version, so saving guesses and comparing does not work either.
    """
    return hmac.new(_version_key, f"{modified}:".encode() + data, hashlib.sha256).hexdigest()


def read_text_and_version(path: str | Path) -> tuple[str, str]:
    """The text and a value that changes with every save, to detect that somebody else changed the file."""
    data, modified = _read(path)
    return _decode(data), _version(data, modified)


def read_version(path: str | Path) -> str | None:
    """Version of the current file, or None without a readable one."""
    try:
        return _version(*_read(path))
    except OSError:
        return None


def write_text(path: str | Path, text: str) -> None:
    """Replace the file. After an error the old content is still there.

    Raises:
        OSError: nothing was saved, for example because the disk is full.
    """
    data = text.encode("utf-8")
    target = Path(os.path.realpath(path))  # a symbolic link stays a link
    with config_lock:
        exists = target.exists()
        if exists and not os.access(target, os.W_OK):  # a replacement would ignore the permission
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
        if exists:
            _tighten(target)  # first, so that the new content and the copies are private from the start
        new = target.with_name(f".{target.name}.tmp")
        try:
            _create(new, data, like=target if exists else None)
            try:
                os.replace(new, target)
            except OSError:
                new.unlink(missing_ok=True)
                raise
        except OSError as e:
            if not exists or e.errno not in _CANNOT_REPLACE:
                raise
            _write_in_place(target, data, _read(target)[0])
        else:
            _sync_directory(target.parent)
