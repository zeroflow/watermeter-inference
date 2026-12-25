"""
One-shot meter reading mode.

Performs a single meter reading pipeline:
  1. Load config
  2. Initialize inference service
  3. Fetch whole image
  4. Extract ROIs
  5. Run inference on each ROI
  6. Calculate total reading
  7. Print result and exit

Entry points:
  run_one_shot(config_path: str) -> int   (async coroutine)
  main(config_path: str)                  (sync wrapper)
"""

import asyncio
import logging
from typing import Dict

from .config_utils import load_runtime_config
from .health import ALIGNMENT_TEXTS
from .image_pipeline import ImagePipeline
from .inference import get_inference_service
from .position_utils import calculate_total as _calculate_total
from .url_guard import UrlRefused

logger = logging.getLogger(__name__)


async def run_one_shot(config_path: str) -> int:
    """
    Perform a single meter reading pipeline.

    Args:
        config_path: Path to the YAML config file.

    Returns:
        0 on success, 1 on any failure.
    """
    # Step 1: Load config
    try:
        config = load_runtime_config(config_path)
    except Exception as e:
        logger.error(f"Failed to load config from {config_path!r}: {e}")
        return 1

    # Step 2: Initialize inference service
    inference = get_inference_service()
    try:
        inference.initialize(config)
    except Exception as e:
        logger.error(f"Failed to initialize inference service: {e}")
        return 1

    # Step 3: Check models loaded
    if not inference.models_loaded:
        logger.error("Inference models failed to load — aborting one-shot run")
        return 1

    # Step 4: Fetch whole image
    pipeline = ImagePipeline(config)
    try:
        image_bytes = await pipeline.fetch_whole_image()
    except UrlRefused as e:
        logger.error(f"The camera address is not allowed: {e}. Change images.src in the configuration")
        return 1
    except Exception as e:
        logger.error(f"Exception fetching image: {e}")
        return 1

    if image_bytes is None:
        logger.error("fetch_whole_image() returned None — HTTP failure")
        return 1

    # Step 5: Extract ROIs (process_whole_image returns (images, AlignmentResult))
    try:
        rois, alignment = pipeline.process_whole_image(image_bytes)
    except Exception as e:
        logger.error(f"Exception processing image: {e}")
        return 1

    if not alignment.success:
        logger.error(
            f"Alignment failed ({alignment.error_reason}, "
            f"failed_marker={alignment.failed_marker}, "
            f"confidences={alignment.marker_confidences}); aborting one-shot run"
        )
        if alignment.error_reason in ALIGNMENT_TEXTS:
            text, hint = ALIGNMENT_TEXTS[alignment.error_reason]
            logger.error(f"The camera image could not be aligned: {text}. {hint}")
        return 1

    if not rois:
        logger.error("No ROIs extracted from image — cannot run inference")
        return 1

    # Step 6: Run inference on each ROI
    predictions: Dict[str, Dict] = {}
    for image_id, (roi_bytes, model_type) in rois.items():
        try:
            result = inference.predict_from_bytes(model_type, roi_bytes, image_id=image_id)
            predictions[image_id] = {
                "id": image_id,
                "class": result["class"],
                "confidence": result["confidence"],
                "model": model_type,
                "image_bytes": roi_bytes,
            }
            if "bin_width" in result:  # discrete classifier arrows: floored class bin (calculate_total)
                predictions[image_id]["bin_width"] = result["bin_width"]
            logger.debug(f"{image_id}: {result['class']} ({result['confidence']:.3f})")
        except Exception as e:
            logger.error(f"Inference failed for {image_id}: {e}")
            predictions[image_id] = {
                "id": image_id,
                "class": "ERROR",
                "confidence": 0.0,
                "model": model_type,
                "image_bytes": roi_bytes,
                "error": str(e),
            }

    # Step 7: Calculate total (no previous value in one-shot mode)
    total, raw_values = _calculate_total(config, predictions)
    if total is None:
        print(f"Meter reading unresolved: {'; '.join(raw_values['notes'])}")
        return 1

    print(f"Meter reading: {total:.4f} m³  (digits={raw_values['digits']}, arrows={raw_values['arrows']})")
    return 0


def main(config_path: str) -> int:
    """Synchronous entry point — runs the async pipeline via asyncio.run()."""
    return asyncio.run(run_one_shot(config_path))
