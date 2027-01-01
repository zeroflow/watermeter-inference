"""Limits on compute-heavy actions: one run at a time and a short cool-down between two starts."""

import math
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

MANUAL_READING = "manual_reading"
SYNTHETIC_GENERATION = "synthetic_generation"
MISLABEL_SCAN = "mislabel_scan"
TRAINING_START = "training_start"
ZIP_IMPORT = "zip_import"
VIEW_SUGGESTION = "view_suggestion"

# Seconds between two starts of the same action. Constants on purpose, not config.
DEFAULT_COOLDOWN = 10
COOLDOWNS = {MANUAL_READING: 5, ZIP_IMPORT: 0, VIEW_SUGGESTION: 0}  # an import of digits can directly follow one of dials


class JobRefused(Exception):
    """An action was not started. ``status_code`` and ``headers`` are ready for the HTTP response."""

    def __init__(self, message: str, status_code: int, retry_after: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.headers = {} if retry_after is None else {"Retry-After": str(retry_after)}


class JobGuard:
    """Decides per action name whether a new run may start.

    The cool-down counts from the last accepted start, so a refused attempt never extends it. Only HTTP routes use
    the guard: cyclic and MQTT readings call the service directly and are never slowed down.

    Args:
        clock: Monotonic time source; injected by the tests.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._running: set[str] = set()
        self._started: dict[str, float] = {}

    def start(self, action: str, busy_message: str, busy: bool = False) -> None:
        """Book one start of ``action``.

        Args:
            action: Name of the action; each has its own cool-down.
            busy_message: Shown to the user when a run is in progress.
            busy: True when the caller already tracks a run in progress itself.

        Raises:
            JobRefused: 409 while a run is in progress, 429 during the cool-down.
        """
        with self._lock:
            self._start_locked(action, busy_message, busy)

    @contextmanager
    def run(self, action: str, busy_message: str) -> Iterator[None]:
        """Like ``start``, and the action counts as running until the block ends."""
        with self._lock:
            self._start_locked(action, busy_message, False)
            self._running.add(action)
        try:
            yield
        finally:
            with self._lock:
                self._running.discard(action)

    def _start_locked(self, action: str, busy_message: str, busy: bool) -> None:
        if busy or action in self._running:
            raise JobRefused(busy_message, 409)
        now = self._clock()
        started = self._started.get(action)
        if started is not None:
            wait = math.ceil(started + COOLDOWNS.get(action, DEFAULT_COOLDOWN) - now)
            if wait > 0:
                raise JobRefused(f"Started again too quickly, try again in {wait} s", 429, retry_after=wait)
        self._started[action] = now


_job_guard = JobGuard()


def get_job_guard() -> JobGuard:
    """Get the process-wide job guard."""
    return _job_guard
