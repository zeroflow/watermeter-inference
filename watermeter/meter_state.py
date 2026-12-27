"""MeterState — pure data container for WatermeterService instance variables.

Groups the scattered state fields that were previously set directly on
WatermeterService into a single object. No business logic lives here.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Dict, Optional

from .dial_fit import DialFit
from .elapsed import AcceptedAt
from .image_watch import ImageWatch


class MeterState:
    """Pure data container holding per-reading state for the meter service."""

    def __init__(self, ha_publish_enabled: bool = False) -> None:
        self.previous_value: Optional[float] = None
        self.accepted_at: Optional[AcceptedAt] = None  # its age: see elapsed.py
        self.started_at: float = time.monotonic()
        self.setup_open: bool = False  # the setup was not finished when the health was last evaluated
        self.ready_since: Optional[float] = None  # time.monotonic() when it was, or None: since the start
        self.reset_at: Optional[float] = None  # time.monotonic() of the last reset
        self.images = ImageWatch()
        self.dial_fit = DialFit()
        self.published_value: Optional[float] = None  # what Home Assistant has, see published_value.py
        self.last_reset: Optional[str] = None  # start of the current meter cycle; None before the first new one
        self.first_after_reset: bool = False  # the owner has reset the value and none was accepted since
        self.consecutive_rejections: int = 0
        # time.monotonic() of the first reading since the last accepted one that had to wait
        self.waiting_since: Optional[float] = None
        self.max_consecutive_rejections: int = 5
        self.leak_warning: bool = False
        self.ha_publish_enabled: bool = ha_publish_enabled
        self.current_state: Dict = {
            "total_value": None,
            "unit": "m³",
            "last_update": None,
            "status": "idle",
            "warnings": [],
            "predictions": [],
            "processing": False,
            "ha_publish_enabled": ha_publish_enabled,
            "leak_warning": False,
            "last_published_value": None,
            "last_published_timestamp": None,
            "last_rejected_value": None,
            "last_rejected_timestamp": None,
            "last_rejected_reasons": [],
            "findings": [],  # the warnings as data, see findings.py; kept while the next reading runs
        }

    @property
    def last_update_time(self) -> Optional[datetime]:
        """Local time of the last accepted value. Setting it means a stored time, from before the start."""
        return self.accepted_at.time if self.accepted_at else None

    @last_update_time.setter
    def last_update_time(self, value: Optional[datetime]) -> None:
        self.accepted_at = AcceptedAt(value) if value else None

    def reset(self) -> None:
        """Clear published/rejected tracking fields and reset counters."""
        self.previous_value = None
        self.last_update_time = None
        self.first_after_reset = self.published_value is not None  # Home Assistant still has it
        self.consecutive_rejections = 0
        self.waiting_since = None
        self.leak_warning = False
        self.current_state["leak_warning"] = False
        self.current_state["last_published_value"] = None
        self.current_state["last_published_timestamp"] = None
        self.current_state["last_rejected_value"] = None
        self.current_state["last_rejected_timestamp"] = None
        self.current_state["last_rejected_reasons"] = []
