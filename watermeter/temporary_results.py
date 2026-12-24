"""In-memory store for results that wait for a confirmation, limited in age and number."""

import threading
import time
from collections.abc import Callable
from typing import Any

MAX_AGE = 30 * 60  # seconds
MAX_ENTRIES = 4


class TemporaryResults:
    """Thread-safe store that forgets each result ``MAX_AGE`` seconds after it was stored.

    Reading a result does not extend its time. Every access drops all expired results.

    Args:
        clock: Monotonic time source; injected by the tests.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[float, Any]] = {}  # key -> (time stored, result), oldest first

    def _purge_locked(self) -> None:
        now = self._clock()
        for key in [key for key, (stored, _) in self._entries.items() if now - stored >= MAX_AGE]:
            del self._entries[key]

    def __setitem__(self, key: str, result: Any) -> None:
        with self._lock:
            self._purge_locked()
            self._entries.pop(key, None)
            self._entries[key] = (self._clock(), result)
            while len(self._entries) > MAX_ENTRIES:
                del self._entries[next(iter(self._entries))]

    def __getitem__(self, key: str) -> Any:
        with self._lock:
            self._purge_locked()
            return self._entries[key][1]

    def __contains__(self, key: str) -> bool:
        with self._lock:
            self._purge_locked()
            return key in self._entries

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            self._purge_locked()
            return self._entries[key][1] if key in self._entries else default

    def pop(self, key: str, default: Any = None) -> Any:
        with self._lock:
            self._purge_locked()
            return self._entries.pop(key)[1] if key in self._entries else default

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
