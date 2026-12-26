"""Recognises the start models that come with the app, also when they were copied or renamed years ago.

They were trained on synthetic images and are only meant for collecting the first images: they misread many digits, and
the same digit in the same way each time. So readings of the digit model cannot give the first value (plausibility.py).
"""

import hashlib
from pathlib import Path

# Weights (.bin) of every start model ever shipped: size and SHA-256. Installs keep the copy they got at their first
# start, so add a new model here and never remove an old one.
_WEIGHTS = {
    "627ed289c9cf0d10080ede0a4e6aff05a082720943a27a0b29aa35e6fd46b561": 6725652,  # digits, February 2026
    "4c8bc642e336b81f0c9ca789d606f6e6bd41582b4afa56882fdd5d72b85932b8": 6725652,  # dials, February 2026
}

_seen: dict[tuple[str, int, int], bool] = {}  # path, size and modification time


def _digest(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def is_start_model(model_path: str | Path | None) -> bool:
    """Whether the model (path of its .xml file) has the weights of a start model. False if it cannot be read."""
    if not isinstance(model_path, str | Path) or not str(model_path):
        return False
    weights = Path(model_path).with_suffix(".bin")
    try:
        stat = weights.stat()
        if stat.st_size not in _WEIGHTS.values():
            return False
        key = (str(weights), stat.st_size, stat.st_mtime_ns)
        if key not in _seen:
            _seen[key] = _digest(weights) in _WEIGHTS
        return _seen[key]
    except (OSError, ValueError):
        return False


def active_start_models(config: dict) -> tuple[str, ...]:
    """What is read by a start model at the moment: "digits", "arrows", both or nothing."""
    inference = config.get("inference") or {}
    types = ["digits"] if is_start_model(inference.get("digits_model")) else []
    # These modes read the dials without a model. Every other value counts as "model", as in inference.py
    if inference.get("arrows_mode") not in ("opencv", "calibrated") and is_start_model(inference.get("arrows_model")):
        types.append("arrows")
    return tuple(types)
