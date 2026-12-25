"""Keeps images of a reading for the training: uncertain ones, and all kinds of them while the collection is on.

It runs after the value was published, and an error never gets out: the reading does not depend on these images.
"""

import logging
from pathlib import Path

from . import json_files
from .data_collector import DataCollector
from .json_files import cause
from .low_confidence_capture import LowConfidenceCapture
from .position_utils import get_position_ids

logger = logging.getLogger(__name__)


class TrainingImages:
    """Saves the images of one reading after the other. ``error`` can be read from any thread."""

    def __init__(self, collector: DataCollector | None = None):
        self.error: str | None = None  # why images are not saved at the moment
        self._capture = LowConfidenceCapture()
        self._collector = collector
        self._failed: dict[Path, str] = {}  # directories in which nothing could be saved, and the cause

    def save(self, config: dict, predictions: dict[str, dict]) -> None:
        """Save what is worth it. Blocks, so call it in a worker thread. Never raises."""
        try:
            failed = self._save_all(config, predictions)
        except Exception as e:
            failed = {Path(): cause(e)}
        self._failed = failed
        error = next(iter(failed.values()), None)
        if error and error != self.error:
            logger.error(f"Training images are not saved: {error}. Readings go on")
        elif self.error and not error:
            logger.info("Training images are saved again")
        self.error = error

    def _save_all(self, config: dict, predictions: dict[str, dict]) -> dict[Path, str]:
        """The directories that do not work, with the cause."""
        failed: dict[Path, str] = {}
        settings = config["low_confidence"]
        folder = Path(settings["save_path"])
        for prediction in predictions.values():
            kind = prediction["model"]
            try:
                if self._collector is not None:  # regardless of the confidence
                    self._collector.collect(kind, prediction["id"], prediction["class"], prediction["image_bytes"])
                if prediction["confidence"] < config["inference"]["confidence_threshold"]:
                    helper = _next_dial(config, predictions, prediction)
                    self._capture.save(settings, prediction["id"], prediction["image_bytes"], kind, helper)
            except Exception as e:
                failed[folder / kind / "input"] = cause(e)

        if settings["save_enabled"] or self._collector is not None:
            # Without a new image nothing else would notice that there is space again
            for directory in self._failed.keys() - failed.keys():
                if directory.is_relative_to(folder):
                    try:
                        json_files.try_directory(directory)
                    except OSError as e:
                        failed[directory] = cause(e)
        return failed


def _next_dial(config: dict, predictions: dict[str, dict], prediction: dict) -> bytes | None:
    """Picture of the next smaller dial, which helps to label this one."""
    _, dials = get_position_ids(config)
    if prediction["model"] != "arrows" or prediction["id"] not in dials[:-1]:
        return None
    following = predictions.get(dials[dials.index(prediction["id"]) + 1])
    return following["image_bytes"] if following else None
