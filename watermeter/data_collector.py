"""
Data collection module for gathering training images with quota enforcement.

Tracks per-class collection counts across model types and ROIs,
persists counters to disk, and enforces configurable quotas.
"""

import copy
import logging
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from watermeter import json_files
from watermeter.image_hash import HashCache, compute_dhash
from watermeter.label_files import save_image

logger = logging.getLogger(__name__)


def _nested_defaultdict():
    """Create a three-level nested defaultdict: model_type -> roi_id -> class_name -> count."""
    return defaultdict(lambda: defaultdict(lambda: defaultdict(int)))


def _defaultdict_from_dict(data: dict) -> defaultdict:
    """Convert a regular nested dict into a three-level nested defaultdict."""
    result = _nested_defaultdict()
    for model_type, rois in data.items():
        for roi_id, classes in rois.items():
            for class_name, count in classes.items():
                result[model_type][roi_id][class_name] = count
    return result


def _defaultdict_to_dict(dd) -> dict:
    """Convert a nested defaultdict to regular dicts for JSON serialization."""
    if isinstance(dd, defaultdict):
        return {k: _defaultdict_to_dict(v) for k, v in dd.items()}
    return dd


def _check_counters(data: dict) -> None:
    """Raise ValueError unless it is model_type -> roi_id -> class_name -> count."""
    counts: list = [data]
    for _ in range(3):
        if not all(isinstance(level, dict) for level in counts):
            raise ValueError("another structure than expected")
        counts = [value for level in counts for value in level.values()]
    if not all(json_files.is_number(count, minimum=0) for count in counts):
        raise ValueError("no usable numbers")


def _training_label(model_type: str, predicted_class: str) -> str:
    """Arrow training labels are floored 0.1 classes: a calibrated reading "3.47" is collected as "3.4"."""
    if model_type != "arrows":
        return predicted_class
    try:
        value = float(predicted_class)
    except (TypeError, ValueError):
        return predicted_class
    if not math.isfinite(value):
        return predicted_class
    return f"{(math.floor(value * 10 + 1e-6) % 100) / 10:.1f}"


class DataCollector:
    """Pure counter logic with quota enforcement for training data collection.

    Tracks how many images have been collected per (model_type, roi_id, class_name)
    and enforces a configurable quota per class. Counters are persisted to disk
    as JSON for survival across restarts.
    """

    COUNTERS_FILENAME = "collection_counts.json"

    def __init__(self, config: dict, save_path: str, data_dir: str):
        """Initialize the DataCollector.

        Args:
            config: Configuration dict with keys:
                - enabled: Whether collection is active
                - quota_per_class: Max images to collect per class
                - dedup_enabled: Whether deduplication is enabled (used in Task 4)
                - dedup_threshold: Similarity threshold for dedup (used in Task 4)
            save_path: Base directory for training data storage.
            data_dir: Persistent data directory for counters file.
        """
        self._enabled = config.get("enabled", False)
        self._quota_per_class = config.get("quota_per_class", 10)
        self._dedup_enabled = config.get("dedup_enabled", False)
        self._dedup_threshold = config.get("dedup_threshold", 10)
        self._save_path = Path(save_path)
        self._data_dir = Path(data_dir)
        self._counters_failed = False

        self._counters = _nested_defaultdict()
        self._load_counters()

    @property
    def _counters_path(self) -> Path:
        """Full path to the counters persistence file."""
        return self._data_dir / self.COUNTERS_FILENAME

    def should_collect(self, model_type: str, roi_id: str, predicted_class: str) -> bool:
        """Check whether an image should be collected for the given class.

        Returns True if collection is enabled and the current count for
        (model_type, roi_id, predicted_class) is below quota_per_class.

        Note: This method does NOT auto-vivify keys in the counters dict.
        It only reads; use increment_counter() to actually bump the count.
        """
        if not self._enabled:
            return False
        # Use .get() to avoid auto-vivifying defaultdict keys
        model_counts = self._counters.get(model_type)
        if model_counts is None:
            return True
        roi_counts = model_counts.get(roi_id)
        if roi_counts is None:
            return True
        current = roi_counts.get(predicted_class, 0)
        return current < self._quota_per_class

    def collect(
        self,
        model_type: str,
        roi_id: str,
        predicted_class: str,
        image_bytes: bytes,
    ) -> bool:
        """Collect an image if quota allows and it's not a duplicate.

        Saves the image to {save_path}/{model_type}/input/ with a timestamped
        filename, performs optional deduplication via perceptual hashing, and
        increments the per-class counter.

        Args:
            model_type: Model type (e.g. "arrows", "digits").
            roi_id: ROI identifier (e.g. "analog_1").
            predicted_class: Predicted class label (e.g. "0.0", "5").
            image_bytes: Raw image bytes (typically JPEG).

        Returns:
            True if image was saved, False if skipped (quota or duplicate).

        Raises:
            OSError: The image could not be saved. It does not count then.
        """
        predicted_class = _training_label(model_type, predicted_class)

        # 1. Quota check
        if not self.should_collect(model_type, roi_id, predicted_class):
            return False

        # 2. Dedup check
        img_hash = None
        if self._dedup_enabled:
            img_hash = compute_dhash(image_bytes)
            if img_hash is not None:
                input_dir = self._save_path / model_type / "input"
                input_dir.mkdir(parents=True, exist_ok=True)
                cache = HashCache(input_dir)
                match = cache.find_near_duplicate(img_hash, self._dedup_threshold)
                if match is not None:
                    logger.debug(
                        "Dedup: skipping %s/%s/%s — near-duplicate of %s",
                        model_type, roi_id, predicted_class, match,
                    )
                    return False

        # 3. Save image
        input_dir = self._save_path / model_type / "input"
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        filename = f"{roi_id}_{timestamp}_label={predicted_class}.jpg"
        filepath = input_dir / filename
        save_image(filepath, image_bytes)
        logger.debug("Saved collection image: %s", filepath)

        # 4. Update hash cache
        if self._dedup_enabled and img_hash is not None:
            cache.add(filename, img_hash)

        # 5. Increment counter
        self._counters[model_type][roi_id][predicted_class] += 1

        # 6. Persist counters
        self._save_counters()

        return True

    def get_counts(self) -> dict:
        """Return a deep copy of the current counters.

        The returned dict is a regular dict (not defaultdict), and modifying
        it will not affect the internal state.
        """
        return copy.deepcopy(_defaultdict_to_dict(self._counters))

    def reset(self) -> None:
        """Clear all counters and delete the persistence file if it exists."""
        self._counters = _nested_defaultdict()
        try:
            if self._counters_path.exists():
                self._counters_path.unlink()
                logger.info("Collection counters file deleted: %s", self._counters_path)
        except OSError as e:
            logger.warning("Failed to delete counters file: %s", e)

    def _load_counters(self) -> None:
        """Load counters from the persistence file; a missing or damaged one starts fresh."""
        data = json_files.load_statistics(self._counters_path, _check_counters)
        if data:
            self._counters = _defaultdict_from_dict(data)
            logger.info("Loaded collection counters from %s", self._counters_path)

    def _save_counters(self) -> None:
        """Persist counters to disk.

        Converts defaultdicts to regular dicts for clean JSON serialization. If that fails, the counts go on in
        memory, and the next image writes them all.
        """
        data = _defaultdict_to_dict(self._counters)
        try:
            json_files.write_json(self._counters_path, data)
        except OSError as e:
            if not self._counters_failed:
                logger.warning(
                    f"The collection counters cannot be saved ({json_files.cause(e)}). They are lost at a restart"
                )
            self._counters_failed = True
            return
        self._counters_failed = False
        logger.debug("Collection counters saved to %s", self._counters_path)
