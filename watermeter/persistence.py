"""
Persistence module for storing state across restarts.
"""

import logging
import math
import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from . import json_files

logger = logging.getLogger(__name__)


def _is_meter_value(value: object) -> bool:
    return json_files.is_number(value, minimum=0)


class StateStore:
    """Simple JSON-based state persistence.

    A missing file is a first start. A file without a usable value is a lost value: it is kept aside as
    ``state.json.damaged``, and this copy marks the loss until the next value is stored or the owner resets the value.

    What belongs on the disk is kept in memory. If it cannot be stored, ``error`` says why, later saves build on it,
    and ``retry()`` tries again.
    """

    def __init__(self, file_path: str):
        self.file_path = Path(file_path)
        self.damaged_path = json_files.damaged_copy(self.file_path)
        self.value_lost = False  # set by load(); in memory too, because the file cannot always be moved
        self.error: Optional[str] = None  # why the last try to store failed
        self._content: Optional[dict] = None  # what belongs on the disk, {} for no file; None before the first look
        self._changed = False  # the content is newer than the file. Without that only the directory is tried
        self._store()

    def save(
        self,
        previous_value: Optional[float],
        last_update_time: Optional[datetime],
        published_value: Optional[float] = None,
        rate_history: Optional[list[tuple[float, datetime]]] = None,
        last_reset: Optional[str] = None,
    ) -> None:
        """Save state to disk. None for ``published_value``, ``rate_history`` or ``last_reset`` keeps what is known.

        Never raises, see ``error``.
        """
        if previous_value is not None:
            self.value_lost = False  # a value counts again. The damaged copy stays until it is really stored
        known = self._known()
        if published_value is None:
            published_value = known.get("published_value")
        if rate_history is None:
            history = known.get("rate_history", [])
        else:
            history = [[value, timestamp.isoformat()] for value, timestamp in rate_history]
        content = {
            "previous_value": previous_value,
            "last_update_time": last_update_time.isoformat() if last_update_time else None,
            "published_value": published_value,
            "rate_history": history,  # unknown to older versions, which ignore it
        }
        last_reset = last_reset or known.get("last_reset")
        if last_reset:
            content["last_reset"] = last_reset  # only from the first new meter cycle on
        self._change(content)

    def retry(self) -> None:
        """Try again to store what could not be stored."""
        if self.error is not None:
            self._store()

    def _change(self, content: dict) -> None:
        self._content = content
        self._changed = True
        self._store()

    def _store(self) -> None:
        try:
            if not self._changed:
                json_files.try_directory(self.file_path.parent)
            else:
                if self._content:
                    json_files.write_json(self.file_path, self._content)
                else:
                    json_files.delete(self.file_path)
                if not self.value_lost:
                    json_files.delete(self.damaged_path)
                self._changed = False
        except Exception as e:
            error = json_files.cause(e)
            if error != self.error:
                logger.error(f"The meter value cannot be stored in {self.file_path}: {error}")
            self.error = error
            return
        if self.error is not None:
            logger.info("The meter value can be stored again")
        self.error = None

    def load(self) -> tuple[Optional[float], Optional[datetime]]:
        """Load the accepted value and its time. ``value_lost`` tells a damaged file from a first start.

        A time that cannot be used is ignored: the value counts, with an unknown age.
        """
        self.value_lost = False
        self._content, self._changed = {}, False
        try:
            state = self._read()
        except (FileNotFoundError, NotADirectoryError):
            logger.info(f"No state file found at {self.file_path}")
            self.value_lost = os.path.exists(self.damaged_path)
            if self.value_lost:
                logger.error("The stored meter value was damaged at an earlier start, and no value was accepted since")
            return None, None
        except OSError as e:  # the file can be fine, so it stays where it is
            logger.error(f"The stored meter value cannot be read: {e}")
            self.value_lost = True
            return None, None
        except ValueError as e:
            self.value_lost = True
            kept = json_files.keep_aside(self.file_path)
            logger.error(f"The stored meter value is lost, {self.file_path} is damaged ({e}); {kept}")
            return None, None

        self._content = state
        previous_value = state.get("previous_value")
        last_update_time = None
        text = state.get("last_update_time")
        if text is not None:
            try:
                last_update_time = datetime.fromisoformat(text)
                if last_update_time.tzinfo is not None:
                    raise ValueError("it has an offset")
                last_update_time.astimezone()  # the health result needs it
            except (TypeError, ValueError, OverflowError) as e:
                logger.warning(f"Ignored the stored time of the last reading, which cannot be used: {e}")
                last_update_time = None

        logger.info(f"State loaded: previous_value={previous_value}, last_update={last_update_time}")
        return previous_value, last_update_time

    def _read(self) -> dict:
        """The stored keys. Raises OSError if there is no readable file, ValueError if it is damaged."""
        state = json_files.read_json(self.file_path)
        value = state.get("previous_value")
        if value is not None and not _is_meter_value(value):
            raise ValueError("the meter value is not a usable number")
        return state

    def forget_lost_value(self) -> None:
        """The owner resets the value: a loss does not matter any more. ``clear()`` then deletes the damaged copy."""
        self.value_lost = False

    def load_published_value(self) -> Optional[float]:
        """The last value for Home Assistant, or None."""
        value = self._known().get("published_value")
        if value is not None and not _is_meter_value(value):
            logger.warning("Ignored the stored value for Home Assistant, which is not a usable number")
            return None
        return value

    def load_last_reset(self) -> Optional[str]:
        """Start of the current meter cycle with its offset, or None if none was announced yet."""
        text = self._known().get("last_reset")
        try:
            return text if text and datetime.fromisoformat(text).tzinfo else None
        except (TypeError, ValueError):
            logger.warning("Ignored the stored start of the meter cycle, which is not a time")
            return None

    def load_rate_history(self, previous_value: Optional[float], max_size: int) -> list[tuple[float, datetime]]:
        """Newest readings that fit ``previous_value``, oldest first.

        Ignored are damaged entries, values above the stored one, times in the future and times out of order.
        """
        entries = self._known().get("rate_history")
        if not isinstance(entries, list) or not isinstance(previous_value, (int, float)):
            return []
        history: list[tuple[float, datetime]] = []
        ignored = 0
        now = datetime.now()
        for entry in reversed(entries):
            if len(history) >= max_size:
                break
            try:
                value, text = entry
                timestamp = datetime.fromisoformat(text)
                newest_allowed = history[-1][1] if history else now
                # A NaN fails every comparison; a time with an offset cannot be compared and raises TypeError
                fits = 0 <= value <= previous_value < math.inf and timestamp <= newest_allowed
            except (TypeError, ValueError):
                fits = False
            if fits and not isinstance(value, bool):
                history.append((float(value), timestamp))
            else:
                ignored += 1
        if ignored:
            logger.warning(f"Ignored {ignored} stored rate history entries that do not fit the stored value")
        return history[::-1]

    def _known(self) -> dict:
        """What belongs on the disk, or an empty dict if there is no readable file."""
        if self._content is None:
            try:
                self._content = self._read()
            except (FileNotFoundError, NotADirectoryError):
                self._content = {}
            except (OSError, ValueError) as e:
                logger.error(f"Failed to read {self.file_path}: {e}")
                self._content = {}
        return self._content

    def clear(self) -> None:
        """Forget the accepted value and its history. What Home Assistant still has stays."""
        if self.value_lost:
            return  # nothing is stored; a declined first value must not end the loss
        published_value, last_reset = self.load_published_value(), self.load_last_reset()
        self._content = {}
        if published_value is not None or last_reset:
            self.save(None, None, published_value=published_value, rate_history=[], last_reset=last_reset)
        else:
            self._change({})


class FailureStore:
    """Ring-buffer of recent pipeline failures, persisted as JSON.

    Schema::

        {
            "records": [
                {
                    "timestamp": iso8601,
                    "reason": str,
                    "stage": "alignment" | "inference",
                    "failed_marker": int | None,
                    "marker_confidences": list[float],
                },
                ...
            ]
        }

    The last ``MAX_RECORDS`` records are retained; older entries are dropped
    on each write.
    """

    MAX_RECORDS = 50

    def __init__(self, file_path):
        self.file_path = Path(file_path)

    def record_failure(
        self,
        *,
        reason: str,
        stage: str = "alignment",
        failed_marker: Optional[int] = None,
        marker_confidences: Optional[List[float]] = None,
    ) -> None:
        """Append a failure record and persist atomically (ring-buffered)."""
        try:
            records = self._load()["records"]
            records.append(
                {
                    "timestamp": datetime.now().isoformat(),
                    "reason": reason,
                    "stage": stage,
                    "failed_marker": failed_marker,
                    "marker_confidences": list(marker_confidences or []),
                }
            )
            records = records[-self.MAX_RECORDS :]
            json_files.write_json(self.file_path, {"records": records})
        except Exception as e:  # never let persistence failure break the pipeline
            logger.error(f"Failed to record failure: {e}")

    def last_failure(self) -> Optional[dict]:
        """Return the most recent failure record, or None if empty."""
        records = self._load()["records"]
        return records[-1] if records else None

    def all_failures(self) -> List[dict]:
        """Return a copy of all currently retained failure records."""
        return list(self._load()["records"])

    def clear(self) -> None:
        """Delete the on-disk failure history."""
        try:
            if self.file_path.exists():
                self.file_path.unlink()
        except Exception as e:
            logger.error(f"Failed to clear failure store: {e}")

    @staticmethod
    def _check(data: dict) -> None:
        records = data.get("records")
        if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
            raise ValueError("records is no list of failures")

    def _load(self) -> dict:
        return json_files.load_statistics(self.file_path, self._check) or {"records": []}
