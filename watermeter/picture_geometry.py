"""How the picture of the camera is corrected: lens, then tilt, then rotation. Used by readings and pages alike."""

import math
from collections.abc import Sequence
from typing import NamedTuple

import cv2
import numpy as np

# Limits of the canvas with tilt. Up to 15 degrees, which is all that is suggested, every lens value and rotation stays
# within them, except lens values with which OpenCV shrinks the whole picture to less than 0.4 of its size (design D4).
MIN_DIVISOR = 0.2  # of a corner; 1 in the middle, 0 at the horizon
MAX_SIDE = 2.5  # of the longer side of the raw image
MAX_PIXELS = 5.0  # of the raw image


class ImpossibleView(ValueError):
    """Tilt and lens do not give a usable picture. The message is meant for the user."""

    def __init__(self) -> None:
        super().__init__("This tilt does not work with this lens correction. Use less tilt or another lens correction.")


class View(NamedTuple):
    """The correction of a raw image. Angles in degrees."""

    lens: float = 0.0  # radial coefficient k1
    tilt_x: float = 0.0  # around the horizontal axis
    tilt_y: float = 0.0  # around the vertical axis
    rotation: float = 0.0  # clockwise

    @classmethod
    def from_config(cls, config: dict) -> "View":
        """Raises ValueError or TypeError for a value that is no number; the running config has none."""
        detection = config.get("detection") or {}
        values = [detection.get(key) or 0 for key in ("fisheye_correction", "tilt_x", "tilt_y", "rotation")]
        view = cls(*(float(value) for value in values))
        if not all(math.isfinite(value) for value in view):
            raise ValueError("a correction is not finite")
        return view


def apply_fisheye_correction(image, k1):
    """Apply radial distortion correction using a single k1 coefficient.

    Args:
        image: BGR image as numpy array
        k1: radial distortion coefficient. Positive=barrel, negative=pincushion, 0=no change.

    Returns:
        Corrected image. Uses alpha=1 to preserve all source pixels (black borders may appear).
    """
    if k1 == 0:
        return image
    h, w = image.shape[:2]
    fx = fy = float(w)
    cx, cy = w / 2.0, h / 2.0
    camera_matrix = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], dtype=np.float64)
    dist_coeffs = np.array([k1, 0, 0, 0, 0], dtype=np.float64)

    # alpha=1 preserves all source pixels; no content is lost (black borders may appear at edges)
    new_camera_matrix, _ = cv2.getOptimalNewCameraMatrix(camera_matrix, dist_coeffs, (w, h), alpha=1, newImgSize=(w, h))

    return cv2.undistort(image, camera_matrix, dist_coeffs, None, new_camera_matrix)


def rotate_image_full(img, rotation_degrees):
    """Rotate image by given degrees, expanding canvas to fit full rotated image.

    Args:
        img: BGR image as numpy array
        rotation_degrees: Rotation angle in degrees (positive = clockwise, negative = counter-clockwise)

    Returns:
        Rotated image with expanded canvas (no corners clipped).
    """
    if rotation_degrees == 0:
        return img
    h, w = img.shape[:2]
    center = (w / 2, h / 2)
    # Negate angle: OpenCV treats positive as CCW, but user expects positive = CW
    angle_cv = -rotation_degrees
    matrix = cv2.getRotationMatrix2D(center, angle_cv, 1.0)

    # Compute expanded bounding box to fit the full rotated image
    cos_a = abs(np.cos(np.radians(rotation_degrees)))
    sin_a = abs(np.sin(np.radians(rotation_degrees)))
    new_w = int(np.ceil(w * cos_a + h * sin_a))
    new_h = int(np.ceil(h * cos_a + w * sin_a))

    # Adjust rotation matrix translation for the new (larger) canvas center
    matrix[0, 2] += (new_w - w) / 2
    matrix[1, 2] += (new_h - h) / 2

    return cv2.warpAffine(img, matrix, (new_w, new_h))


def correct(image: np.ndarray, view: View) -> np.ndarray:
    """The corrected image. Without tilt it is the same as in versions that did not know tilt, pixel by pixel.

    Raises ImpossibleView, only with tilt and before anything is calculated.
    """
    if not (view.tilt_x or view.tilt_y):
        return rotate_image_full(apply_fisheye_correction(image, view.lens), view.rotation)
    geometry = Geometry(view, image.shape[1], image.shape[0])
    return cv2.warpPerspective(apply_fisheye_correction(image, view.lens), geometry.matrix, geometry.size)


class Geometry:
    """The way of points through ``correct`` for raw images of one size.

    ``size`` is width and height of the corrected image, ``matrix`` leads there from the image after the lens step.
    """

    def __init__(self, view: View, width: int, height: int):
        self.view = view
        self._camera = np.array([[width, 0, width / 2], [0, width, height / 2], [0, 0, 1]], dtype=np.float64)
        self._lens = np.array([view.lens, 0, 0, 0, 0], dtype=np.float64)
        self._flat = self._camera
        if view.lens:
            self._flat, _ = cv2.getOptimalNewCameraMatrix(
                self._camera, self._lens, (width, height), alpha=1, newImgSize=(width, height)
            )
        if view.tilt_x or view.tilt_y:
            self.matrix, self.size = self._tilted(width, height)
        else:
            self.matrix, self.size = self._rotated(width, height)

    def _rotated(self, width: int, height: int) -> tuple[np.ndarray, tuple[int, int]]:
        """As in ``rotate_image_full``."""
        if not self.view.rotation:
            return np.eye(3), (width, height)
        turn = math.radians(self.view.rotation)
        c, s = abs(np.cos(turn)), abs(np.sin(turn))
        size = int(np.ceil(width * c + height * s)), int(np.ceil(height * c + width * s))
        matrix = cv2.getRotationMatrix2D((width / 2, height / 2), -self.view.rotation, 1.0)
        matrix[:, 2] += (size[0] - width) / 2, (size[1] - height) / 2
        return np.vstack([matrix, [0, 0, 1]]), size

    def _tilted(self, width: int, height: int) -> tuple[np.ndarray, tuple[int, int]]:
        """Tilt and rotation in one step, on a canvas that holds all corners. Raises ImpossibleView."""
        tilt, _ = cv2.Rodrigues(np.radians([self.view.tilt_x, self.view.tilt_y, 0.0]))
        c, s = math.cos(math.radians(self.view.rotation)), math.sin(math.radians(self.view.rotation))
        turn = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
        matrix = turn @ self._flat @ tilt @ np.linalg.inv(self._flat)
        corners = np.array([[0, 0, 1], [width, 0, 1], [width, height, 1], [0, height, 1]]) @ matrix.T
        if not (np.isfinite(corners).all() and corners[:, 2].min() > MIN_DIVISOR):
            raise ImpossibleView
        corners = corners[:, :2] / corners[:, 2:]
        low = corners.min(axis=0)
        size = np.ceil(corners.max(axis=0) - low)
        fits = size.min() >= 1 and size.max() <= MAX_SIDE * max(width, height)
        if not (fits and size.prod() <= MAX_PIXELS * width * height):  # also if it is no number
            raise ImpossibleView
        return np.array([[1, 0, -low[0]], [0, 1, -low[1]], [0, 0, 1]]) @ matrix, (int(size[0]), int(size[1]))

    @property
    def evening(self) -> np.ndarray:
        """Leads from the corrected image to equal proportions (2 x 2).

        With a strong lens value OpenCV stretches width and height differently, before the image is turned. Circles on
        the meter are ellipses then.
        """
        turn = math.radians(self.view.rotation)
        c, s = math.cos(turn), math.sin(turn)
        rotation = np.array([[c, -s], [s, c]])
        return rotation @ np.diag([1.0, self._flat[0, 0] / self._flat[1, 1]]) @ rotation.T

    def forward(self, points: Sequence | np.ndarray) -> np.ndarray:
        """Where points of the raw image are in the corrected one (n x 2)."""
        flat = np.asarray(points, dtype=np.float64).reshape(-1, 1, 2)
        if not len(flat):
            return flat.reshape(-1, 2)
        if self.view.lens:
            steps = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 60, 1e-7)
            flat = cv2.undistortPointsIter(flat, self._camera, self._lens, None, self._flat, steps)
        return cv2.perspectiveTransform(flat, self.matrix).reshape(-1, 2)

    def backward(self, points: Sequence | np.ndarray) -> np.ndarray:
        """Where points of the corrected image are in the raw one (n x 2)."""
        corrected = np.asarray(points, dtype=np.float64).reshape(-1, 1, 2)
        flat = cv2.perspectiveTransform(corrected, np.linalg.inv(self.matrix)).reshape(-1, 2)
        if not self.view.lens:
            return flat
        rays = (flat - self._flat[:2, 2]) / (self._flat[0, 0], self._flat[1, 1])
        rays *= 1 + self.view.lens * (rays**2).sum(axis=1, keepdims=True)
        return rays * self._camera[0, 0] + self._camera[:2, 2]


def carry(region: dict, before: Geometry, after: Geometry) -> dict:
    """A region (shares of the corrected image) that shows the same part of the meter after another correction.

    The centre is exact. The size follows the local scale, and the edges stay level and upright. Raises ValueError if
    the place cannot be calculated, which happens in the corners with a very strong lens correction.
    """
    width, height = region["width"] * before.size[0], region["height"] * before.size[1]
    centre = np.array([region["x"] * before.size[0] + width / 2, region["y"] * before.size[1] + height / 2])
    step = 5.0
    raw = before.backward([centre, centre + (step, 0), centre + (0, step)])
    places = after.forward(raw)
    if not np.abs(after.backward(places) - raw).max() < 1:  # also if it is no number
        raise ValueError("a region cannot be carried")
    middle, right, down = places
    (a, b), (c, d) = (right - middle) / step, (down - middle) / step
    scale = math.sqrt(abs(a * d - b * c))
    if round(math.degrees(math.atan2(b - c, a + d)) / 90) % 2:
        width, height = height, width
    shares = width * scale / after.size[0], height * scale / after.size[1]
    result = {}
    for corner, side, place, share in zip("xy", ("width", "height"), middle / after.size, shares):
        low, high = max(0.0, place - share / 2), min(1.0, place + share / 2)
        result[corner], result[side] = round(float(low), 4), round(float(high - low), 4)
    return {key: result[key] for key in ("x", "y", "width", "height")}


def hits(regions: list[dict], points: np.ndarray, geometry: Geometry, limit: float) -> bool:
    """Whether every region has a raw point of its own near its centre, at most ``limit`` of its size away."""
    if not regions or len(points) < len(regions):
        return False
    places = geometry.forward(points) / geometry.size
    taken = set()
    for region in regions:
        off = (places - (region["x"], region["y"])) / (region["width"], region["height"]) - 0.5
        distance = np.hypot(*off.T)
        nearest = int(distance.argmin())
        if distance[nearest] > limit or nearest in taken:
            return False
        taken.add(nearest)
    return True
