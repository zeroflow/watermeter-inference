"""Collects images of the readings for training (``inference.data_collection``), whatever their confidence."""

import logging
import shutil
from datetime import datetime
from pathlib import Path

from .image_filter import SeenImages, name_reading, picture
from .label_files import save_image

logger = logging.getLogger(__name__)

MIN_FREE_BYTES = 2 * 10**9


def lacks_space(folder: Path) -> bool:
    """Whether too little space is free for collecting. False if that is unknown: saving then says what is wrong."""
    try:
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        usage = shutil.disk_usage(folder)
    except OSError:
        return False
    return usage.total > 0 and usage.free < MIN_FREE_BYTES


def collect(
    folder: Path, seen: SeenImages | None, model_type: str, position: str, predicted: str, image: bytes
) -> bool:
    """Save an image unless ``seen`` has the same view. Returns whether it was saved.

    Raises:
        OSError: The image could not be saved. It does not count as seen then.
    """
    reading = name_reading(model_type, predicted)
    view = picture(image) if seen else None
    if seen and seen.contains(model_type, position, reading, view):
        return False
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    path = folder / model_type / "input" / f"{position}_{timestamp}_label={reading}.jpg"
    save_image(path, image)
    logger.debug("Collected %s", path)
    if seen:
        seen.add(model_type, position, reading, view)
    return True
