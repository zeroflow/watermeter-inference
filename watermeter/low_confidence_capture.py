"""
Low Confidence Image Capture
Saves low-confidence predictions for later manual labeling and training.
"""

import logging
import time
from datetime import datetime
from pathlib import Path

from .image_filter import SeenImages, picture
from .label_files import save_image

logger = logging.getLogger(__name__)


class LowConfidenceCapture:
    """Handles saving low-confidence images for manual review and training."""

    def __init__(self):
        self.last_save_times: dict[str, float] = {}

    def save(
        self,
        config: dict,
        image_id: str,
        image_bytes: bytes,
        image_class: str,
        next_image_bytes: bytes | None = None,
        reading: str | None = None,
        seen: SeenImages | None = None,
    ) -> None:
        """
        Save a low confidence image for later training. Blocks, and raises if the image cannot be saved.

        Args:
            config: The ``low_confidence`` section
            image_id: Image identifier
            image_bytes: Image data
            image_class: "digits" or "arrows"
            next_image_bytes: Optional image of the next smaller dial (for annotation help)
            reading: What was read. It is only compared: a suggestion would mislead, as it is uncertain
            seen: The images to compare with; None saves duplicates too
        """
        if not config["save_enabled"]:
            return

        # Check rate limiting
        now = time.time()
        last_save = self.last_save_times.get(image_id, 0)
        if now - last_save < config["save_rate_limit"]:
            logger.debug(f"Rate limit: skipping save for {image_id}")
            return

        view = picture(image_bytes) if seen else None
        if seen and seen.contains(image_class, image_id, reading, view):
            logger.debug(f"Skipping {image_id}: there is an image of the same view")
            return

        # Save to the input folder for manual review, with the next dial if provided (helps with annotation)
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        save_path = Path(config["save_path"]) / image_class / "input" / f"{image_id}_{timestamp}.jpg"
        save_image(save_path, image_bytes, next_image_bytes)
        logger.info(f"Saved low confidence image: {save_path}")
        if seen:
            seen.add(image_class, image_id, reading, view)

        # Update rate limit
        self.last_save_times[image_id] = now
