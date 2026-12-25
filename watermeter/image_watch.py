"""Knows whether the camera sent the same image again. Kept in memory only: after a restart every image is new."""

import hashlib
import time
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Image:
    """One image of the camera: a hash of its data, and ``time.monotonic()`` when it arrived for the first time."""

    id: str
    arrived: float


class ImageWatch:
    def __init__(self) -> None:
        self.current: Image | None = None  # image of the running or last reading; None if it was not complete
        self._last: Image | None = None  # last complete image, and when it arrived most recently
        self._last_seen = 0.0
        self._judged: str | None = None

    def arrived(self, parts: Mapping[str, bytes], expected: int = 1) -> None:
        """Note a fetched image, or all separate images of one reading.

        If some of the ``expected`` ones are missing, the fetch has failed: it says nothing about the camera.
        """
        if len(parts) < expected:
            self.current = None
            return
        digest = hashlib.sha256()
        for name, data in parts.items():
            digest.update(f"{name}:{len(data)}:".encode())
            digest.update(data)
        image_id = digest.hexdigest()
        self._last_seen = time.monotonic()
        if self._last is None or self._last.id != image_id:
            self._last = Image(image_id, self._last_seen)
        self.current = self._last

    @property
    def unchanged_s(self) -> float:
        """Time between the first and the latest arrival of the last image."""
        return self._last_seen - self._last.arrived if self._last else 0.0

    def judge(self) -> bool:
        """Whether this is the first result for the current image, and remember it."""
        if self.current is None:
            return True
        first = self.current.id != self._judged
        self._judged = self.current.id
        return first

    def forget_result(self) -> None:
        """After a reset or a manual value, the result of the same image counts again."""
        self._judged = None
