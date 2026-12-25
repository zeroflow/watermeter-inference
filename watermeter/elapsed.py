"""How long ago the last value was accepted. The only place that answers this, for the health and for every check.

While the service runs, the monotonic clock counts, so a wrong or corrected clock of the host changes nothing. The
clock of the host is only used for a value from before the start.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from .image_watch import Image

if TYPE_CHECKING:
    from .meter_state import MeterState

# A stored time may be this much younger than the start: clocks are adjusted by small steps all the time
_CLOCK_SLACK_S = 60


@dataclass(frozen=True)
class AcceptedAt:
    """When a value was accepted."""

    time: datetime  # local time, for the state file and for people
    clock: float | None = None  # time.monotonic(); None for a value from before the start
    image: Image | None = None  # the image it was read from; None for a value entered by hand

    @classmethod
    def now(cls, image: Image | None = None) -> AcceptedAt:
        return cls(datetime.now(), time.monotonic(), image)


def seconds_since(clock: float | None) -> float | None:
    """Age of a time noted with ``time.monotonic()``."""
    return None if clock is None else time.monotonic() - clock


def reading_age(state: MeterState) -> float | None:
    """Seconds since the last value was accepted; None if there is none or if its stored time cannot be right."""
    accepted = state.accepted_at
    if accepted is None:
        return None
    if accepted.clock is not None:
        return seconds_since(accepted.clock)
    # astimezone(): subtracting naive local times is off by an hour when daylight saving time changes
    age = (datetime.now().astimezone() - accepted.time.astimezone()).total_seconds()
    uptime = time.monotonic() - state.started_at
    if age < uptime - _CLOCK_SLACK_S:
        return None  # it was accepted before the start, so one of the two times is wrong
    return max(age, uptime)


def flow_seconds(state: MeterState) -> float | None:
    """Seconds in which the water between the last value and the current image has flowed. None as above.

    They count from image to image: a camera can send the same one for several readings.
    """
    seconds = reading_age(state)
    if seconds is None:
        return None
    accepted, image = state.accepted_at, state.images.current
    if accepted.clock is not None and accepted.image is not None:
        seconds += accepted.clock - accepted.image.arrived
    since_arrival = time.monotonic() - image.arrived if image else 0.0
    # An image from before the last value, or the one it was read from, only gives the time until now
    return seconds - since_arrival if since_arrival < seconds else seconds
