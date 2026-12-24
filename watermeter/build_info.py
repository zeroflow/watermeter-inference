"""Identifies the served web UI, so open pages notice an update (and ignore a plain restart)."""

import hashlib
from functools import lru_cache
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def build_id() -> str:
    """Hash of the templates and static files, computed once per process."""
    digest = hashlib.sha256()
    for directory in ("templates", "static"):
        for path in sorted((_PKG_DIR / directory).rglob("*")):
            if path.is_file():
                digest.update(path.relative_to(_PKG_DIR).as_posix().encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()[:12]
