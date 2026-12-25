"""MeterState — pure data container for WatermeterService instance variables.

Groups the scattered state fields that were previously set directly on
WatermeterService into a single object. No business logic lives here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional


class MeterState:
    """Pure data container holding per-reading state for the meter service."""

    def __init__(self, ha_publish_enabled: bool = False) -> None:
        self.previous_value: Optional[float] = None
        self.last_update_time: Optional[datetime] = None
        self.published_value: Optional[float] = None  # what Home Assistant has, see published_value.py
        self.last_reset: Optional[str] = None  # start of the current meter cycle; None before the first new one
        self.first_after_reset: bool = False  # the owner has reset the value and none was accepted since
        self.consecutive_rejections: int = 0
        self.waiting_since: Optional[datetime] = None  # first reading since the last accepted one that had to wait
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
