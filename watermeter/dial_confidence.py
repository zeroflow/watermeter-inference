"""How sure a regression dial model is: how much its result moves when the image is shifted a little.

A regression model has one output, the position, and nothing that says how sure it is. A needle that is read well
gives nearly the same position when the image is moved by a few pixels.
"""

import cv2
import numpy as np

SHIFT = 0.03  # of the image size
_DIRECTIONS = ((SHIFT, 0.0), (-SHIFT, 0.0), (0.0, SHIFT), (0.0, -SHIFT))


def shifted_copies(tensor: np.ndarray) -> list[np.ndarray]:
    """Four copies of a model input of shape (1, 3, height, width), moved right, left, down and up."""
    image = tensor[0].transpose(1, 2, 0).astype(np.float32)
    height, width = image.shape[:2]
    copies = []
    for dx, dy in _DIRECTIONS:
        move = np.float32([[1, 0, dx * width], [0, 1, dy * height]])
        moved = cv2.warpAffine(image, move, (width, height), borderMode=cv2.BORDER_REPLICATE)
        copies.append(moved.transpose(2, 0, 1)[np.newaxis, ...])
    return copies


def shift_confidence(position: float, shifted_positions: list[float]) -> float:
    """1 minus the largest distance on the dial between ``position`` and those of the copies, at least 0."""
    distance = np.abs(np.array(shifted_positions) - position) % 10
    # A result that is not a number makes the maximum NaN; max() then keeps 0.0
    return max(0.0, 1.0 - float(np.minimum(distance, 10 - distance).max()))
