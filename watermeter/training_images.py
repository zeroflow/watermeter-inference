"""Keeps images of a reading for the training: uncertain ones, and all kinds of them while the collection is on.

It runs after the value was published, and an error never gets out: the reading does not depend on these images.
"""

import logging
from pathlib import Path

from . import json_files
from .data_collector import MIN_FREE_BYTES, collect, lacks_space
from .image_filter import SeenImages, StoredImages
from .json_files import cause
from .low_confidence_capture import LowConfidenceCapture
from .position_utils import get_position_ids

logger = logging.getLogger(__name__)

WAIT_FOR_STORED_S = 1.0  # the next reading waits for this one, so it must not take long


class TrainingImages:
    """Saves the images of one reading after the other. ``error`` and ``paused`` can be read from any thread."""

    def __init__(self, collection: dict | None = None):
        """``collection``: the section ``inference.data_collection``."""
        self.error: str | None = None  # why images are not saved at the moment
        self.paused: str | None = None  # why the collection does not go on; uncertain images are saved
        self._capture = LowConfidenceCapture()
        collection = collection or {}
        self._collecting = bool(collection.get("enabled", False))
        self._filter_collection = bool(collection.get("dedup_enabled", True))
        self._stored: StoredImages | None = None
        self._stored_for: tuple[Path, bool] | None = None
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
        filter_uncertain = settings.get("dedup_enabled", True)
        seen = None
        if self._collecting and self._filter_collection or settings["save_enabled"] and filter_uncertain:
            seen = self._known_images(folder, settings.get("dedup_scope", "input+ground_truth") != "input")
        # Until the stored images are known, new ones could be duplicates. Uncertain ones are rare and saved anyway
        collecting = self._may_collect(folder) and (seen is not None or not self._filter_collection)
        for prediction in predictions.values():
            kind = prediction["model"]
            try:
                if collecting:  # regardless of the confidence
                    known = seen if self._filter_collection else None
                    collect(folder, known, kind, prediction["id"], prediction["class"], prediction["image_bytes"])
                if prediction["confidence"] < config["inference"]["confidence_threshold"]:
                    helper = _next_dial(config, predictions, prediction)
                    known = seen if filter_uncertain else None
                    self._capture.save(
                        settings, prediction["id"], prediction["image_bytes"], kind, helper, prediction["class"], known
                    )
            except Exception as e:
                failed[folder / kind / "input"] = cause(e)

        if settings["save_enabled"] or self._collecting:
            # Without a new image nothing else would notice that there is space again
            for directory in self._failed.keys() - failed.keys():
                if directory.is_relative_to(folder):
                    try:
                        json_files.try_directory(directory)
                    except OSError as e:
                        failed[directory] = cause(e)
        return failed

    def _known_images(self, folder: Path, labelled: bool) -> SeenImages | None:
        """The images to compare with, or None while they are still being read."""
        if self._stored is None or self._stored_for != (folder, labelled):
            self._stored, self._stored_for = StoredImages(folder, labelled), (folder, labelled)
        return self._stored if self._stored.complete(WAIT_FOR_STORED_S) else None

    def _may_collect(self, folder: Path) -> bool:
        if not self._collecting:
            return False
        paused = f"less than {MIN_FREE_BYTES // 10**9} GB is free" if lacks_space(folder) else None
        if paused and not self.paused:
            logger.warning(f"The collection of training images is paused: {paused}. Readings go on")
        elif self.paused and not paused:
            logger.info("The collection of training images goes on")
        self.paused = paused
        return paused is None


def _next_dial(config: dict, predictions: dict[str, dict], prediction: dict) -> bytes | None:
    """Picture of the next smaller dial, which helps to label this one."""
    _, dials = get_position_ids(config)
    if prediction["model"] != "arrows" or prediction["id"] not in dials[:-1]:
        return None
    following = predictions.get(dials[dials.index(prediction["id"]) + 1])
    return following["image_bytes"] if following else None
