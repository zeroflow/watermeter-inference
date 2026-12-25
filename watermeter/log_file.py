"""The optional log file next to the container log."""

import logging
import logging.handlers
import os

from .json_files import cause

logger = logging.getLogger(__name__)

DEFAULT_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"


def add_log_file(config: dict) -> None:
    """Log to ``logging.file`` as well, if it is set. A file that cannot be opened is no reason to stop."""
    path = config.get("file")
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=10 * 1024 * 1024, backupCount=5)
    except (OSError, TypeError, ValueError) as e:
        logger.error(
            f"The log file of the setting logging.file cannot be opened ({cause(e)}). Only the container log is used"
        )
        return
    handler.setFormatter(logging.Formatter(config.get("format", DEFAULT_FORMAT)))
    logging.getLogger().addHandler(handler)
