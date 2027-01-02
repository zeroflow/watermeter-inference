"""Calculates lens, tilt and rotation from the scale marks of the dials in a raw camera image.

Every mark of a dial with ten marks lies at a multiple of 36 degrees on a circle, and every zero points up. One fit over
all dials finds the correction that makes this true. It fixes the rotation only modulo 36 degrees; straight edges near
the dials, which are level or upright on a meter, choose among the possible angles. Which side is up stays open.

Pure calculation: nothing is read from or written to the config. All distances are pixels of an image whose longer side
is ``SIZE``, so the limits hold for every camera.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

import cv2
import numpy as np

from .opencv_arrows import USUAL_VALUE_MIN, adapted_value_min, colour_settings, detect_color_mask
from .picture_geometry import Geometry, ImpossibleView, View

SIZE = 1600
STEP = 36.0  # degrees between two marks

MIN_DIALS = 2
MIN_DIAL_MARKS = 5
# Limits of a clear result. Measured values are in the design of the change "suggest-view" (D2).
MIN_MARKS = 14
MIN_FITTING = 0.8  # share of the marks
MAX_ERROR = 1.5  # pixels
MAX_LENS_DEVIATION = 0.035
MAX_LENS = 1.0
MAX_TILT = 15.0  # degrees
MIN_SUPPORT = 1.5  # of the best direction against the next one
TILT_FROM = 2.0  # degrees; below, tilt improves nothing

NO_NEEDLES = (
    "No suggestion. Fewer than two needles were found. The dials have to be visible and lit, and the needles need the "
    "colour that is set for them, which is red unless you changed it."
)
NO_SCALE = "No suggestion. The scale marks of at least two dials have to be visible and sharp."
NOT_CLEAR = (
    "No suggestion. The scale marks do not give a clear result. This works for dials with ten marks from 0 to 9. "
    "Set the values by hand."
)


class NoSuggestion(Exception):
    """The image gives no clear result. The message is meant for the user."""


class NeedleColour(NamedTuple):
    """Arguments of ``detect_color_mask``, as under ``inference.opencv_arrows``."""

    hue_ranges: list[list[int]] | None = None
    saturation_min: int = 50
    value_min: float | None = None  # not set: adapts to the picture

    @classmethod
    def from_config(cls, config: dict) -> "NeedleColour":
        return cls(**colour_settings(config.get("inference")))

    def for_picture(self, image: np.ndarray) -> "NeedleColour":
        """With the limit for this picture as a number, if none is set."""
        if self.value_min is not None:
            return self
        return self._replace(value_min=adapted_value_min(image, self.hue_ranges, self.saturation_min))


@dataclass(frozen=True)
class Dial:
    """A dial in the scaled image: its marks (n x 2), and centre and radius of their circle."""

    marks: np.ndarray
    centre: np.ndarray
    radius: float


@dataclass(frozen=True)
class Suggestion:
    """Values for the correction. Angles in degrees; the lens value is the coefficient k1."""

    rotation: float
    lens: float
    tilt_x: float
    tilt_y: float
    dials: int
    direction_sure: bool
    sideways: float  # how far the camera looks from the side, also if no tilt is suggested


class _Fit(NamedTuple):
    lens: float
    turn_x: float  # radians, as the two below
    turn_y: float
    rotation: float
    error: float
    fitting: int  # marks
    lens_deviation: float

    @property
    def tilt(self) -> float:
        return math.degrees(math.hypot(self.turn_x, self.turn_y))


def suggest(image: np.ndarray, rotation: float, colour: NeedleColour, with_tilt: bool = True) -> Suggestion:
    """Lens, tilt and rotation for a raw image.

    Args:
        image: as the camera sent it, BGR.
        rotation: the present one. Of the possible results the nearest is taken.
        with_tilt: False gives the best values without tilt.

    Raises:
        NoSuggestion: there is no clear result.
    """
    scaled = _scaled(image)
    if colour.value_min is not None:
        return _suggest(scaled, image.shape, rotation, colour, with_tilt)
    try:
        return _suggest(scaled, image.shape, rotation, colour._replace(value_min=USUAL_VALUE_MIN), with_tilt)
    except NoSuggestion:
        # Not the other way round: a lower limit takes some scale marks for a part of the needle
        adapted = colour.for_picture(scaled)
        if adapted.value_min >= USUAL_VALUE_MIN:
            raise
    return _suggest(scaled, image.shape, rotation, adapted, with_tilt)


def _suggest(scaled: np.ndarray, shape: tuple, rotation: float, colour: NeedleColour, with_tilt: bool) -> Suggestion:
    """``suggest`` for the scaled image of a raw one of this ``shape``, with one limit."""
    height, width = scaled.shape[:2]
    needles = _needles(scaled, colour)
    if len(needles) < MIN_DIALS:
        raise NoSuggestion(NO_NEEDLES)
    dials = _dials(scaled, needles, colour)
    if len(dials) < MIN_DIALS:
        raise NoSuggestion(NO_SCALE)

    # Judged with tilt in any case: a camera that looks from the side gives no bad image
    fit = _best_fit(dials, width, height, tilted=True)
    marks = sum(len(dial.marks) for dial in dials)
    clear = (
        fit is not None
        and fit.fitting >= max(MIN_MARKS, MIN_FITTING * marks)
        and fit.error <= MAX_ERROR
        and fit.lens_deviation <= MAX_LENS_DEVIATION
        and abs(fit.lens) <= MAX_LENS
        and fit.tilt <= MAX_TILT
    )
    if not clear:
        raise NoSuggestion(NOT_CLEAR)
    tilt = fit.tilt
    if not with_tilt or tilt < TILT_FROM:
        fit = _best_fit(dials, width, height, tilted=False)
        if fit is None or abs(fit.lens) > MAX_LENS:
            raise NoSuggestion(NOT_CLEAR)

    steps, sure = _direction(scaled, dials, fit)
    found = math.degrees(fit.rotation)
    possible = [found + STEP * step for step in steps]
    nearest = min(
        (_wrapped(angle + turn) for angle in possible for turn in (0, 180)), key=lambda a: _apart(a, rotation)
    )
    suggestion = Suggestion(
        rotation=_rounded(nearest, 1),
        lens=_rounded(fit.lens, 2),
        tilt_x=_rounded(math.degrees(fit.turn_x), 1),
        tilt_y=_rounded(math.degrees(fit.turn_y), 1),
        dials=len(dials),
        direction_sure=sure,
        sideways=round(tilt, 1),
    )
    try:
        view = View(suggestion.lens, suggestion.tilt_x, suggestion.tilt_y, suggestion.rotation)
        Geometry(view, shape[1], shape[0])
    except ImpossibleView:
        raise NoSuggestion(NOT_CLEAR) from None
    return suggestion


def dial_centres(image: np.ndarray, colour: NeedleColour) -> np.ndarray:
    """Centres of the dials that are found in a raw image, in its own pixels (n x 2)."""
    scaled = _scaled(image)
    colour = colour.for_picture(scaled)
    dials = _dials(scaled, _needles(scaled, colour), colour)
    factor = max(image.shape[:2]) / SIZE
    return np.array([dial.centre for dial in dials]).reshape(-1, 2) * factor


def _rounded(value: float, digits: int) -> float:
    return round(value, digits) + 0.0  # not -0.0


def _wrapped(angle: float) -> float:
    return (angle + 180) % 360 - 180


def _apart(a: float, b: float) -> float:
    return abs(_wrapped(a - b))


def _scaled(image: np.ndarray) -> np.ndarray:
    factor = SIZE / max(image.shape[:2])
    if factor == 1:
        return image
    method = cv2.INTER_CUBIC if factor > 1 else cv2.INTER_AREA
    return cv2.resize(image, None, fx=factor, fy=factor, interpolation=method)


# ----- Dials -----


def _needles(image: np.ndarray, colour: NeedleColour) -> list[tuple[np.ndarray, float]]:
    """Centre and length of the spots that can be needles, the largest first."""
    mask = cv2.morphologyEx(detect_color_mask(image, *colour), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    found = []
    for i, (x, y, w, h, area) in enumerate(stats):
        if i == 0 or area < 1200:
            continue
        ys, xs = np.nonzero(labels[y : y + h, x : x + w] == i)
        (cx, cy), sides, _ = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
        long, short = max(sides), max(1.0, min(sides))
        if 1.2 < long / short < 4 and area > 0.45 * long * short:
            found.append((area, np.array([cx + x, cy + y]), long))
    found.sort(key=lambda needle: -needle[0])
    return [(centre, length) for _, centre, length in found[:8]]


def _strokes(image: np.ndarray, colour: NeedleColour) -> np.ndarray:
    """Small dark strokes: centre and direction (n x 4)."""
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    dark = cv2.adaptiveThreshold(grey, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 12)
    dark[cv2.dilate(detect_color_mask(image, *colour), np.ones((5, 5), np.uint8)) > 0] = 0
    _, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    found = []
    for i in np.nonzero((stats[:, 4] >= 30) & (stats[:, 4] <= 700))[0]:
        x, y, w, h, area = stats[i]
        ys, xs = np.nonzero(labels[y : y + h, x : x + w] == i)
        (cx, cy), (a, b), angle = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
        long, short = max(a, b), max(1.0, min(a, b))
        if 1.35 <= long / short <= 8 and area >= 0.55 * max(1.0, a * b):
            turn = math.radians(angle if a >= b else angle + 90)
            found.append((cx + x, cy + y, math.cos(turn), math.sin(turn)))
    return np.array(found, dtype=float).reshape(-1, 4)


def _dials(image: np.ndarray, needles: Sequence[tuple[np.ndarray, float]], colour: NeedleColour) -> list[Dial]:
    strokes = _strokes(image, colour)
    dials: list[Dial] = []
    for centre, length in needles:
        dial = _dial(strokes, centre, length)
        # Red print beside a needle must not make one dial count twice
        if dial and all(np.hypot(*(dial.centre - other.centre)) > other.radius for other in dials):
            dials.append(dial)
    return dials


def _dial(strokes: np.ndarray, needle: np.ndarray, length: float) -> Dial | None:
    """The circle around a needle with the most strokes that lie on it and point to its centre."""
    near = strokes[np.hypot(*(strokes[:, :2] - needle).T) < 1.5 * length]
    if len(near) < MIN_DIAL_MARKS:
        return None
    radii = np.linspace(0.6, 1.15, 12) * length
    best, result = MIN_DIAL_MARKS - 1, None
    for dx in np.linspace(-0.5, 0.5, 13) * length:
        for dy in np.linspace(-0.5, 0.5, 13) * length:
            centre = needle + (dx, dy)
            way = near[:, :2] - centre
            distance = np.maximum(np.hypot(*way.T), 1.0)
            points_in = np.abs(way[:, 0] * near[:, 3] - way[:, 1] * near[:, 2]) / distance < 0.22
            on_circle = points_in & (np.abs(distance / radii[:, None] - 1) < 0.1)
            number = on_circle.sum(axis=1)
            i = int(number.argmax())
            if number[i] > best:
                best, result = number[i], Dial(near[on_circle[i], :2], centre, float(radii[i]))
    return result


# ----- Fit -----


def _corrected(points: np.ndarray, fit: Sequence[float], width: int, height: int) -> np.ndarray:
    """Raw points after lens, tilt and rotation, with the same model as picture_geometry.py but without its canvas."""
    lens, turn_x, turn_y, rotation = fit[:4]
    camera = np.array([[width, 0, width / 2], [0, width, height / 2], [0, 0, 1.0]])
    flat = cv2.undistortPoints(
        np.asarray(points, dtype=float).reshape(-1, 1, 2), camera, np.array([lens, 0, 0, 0, 0.0])
    ).reshape(-1, 2)
    tilt, _ = cv2.Rodrigues(np.array([turn_x, turn_y, 0.0]))
    c, s = math.cos(rotation), math.sin(rotation)
    matrix = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]) @ tilt
    seen = np.column_stack([flat, np.ones(len(flat))]) @ matrix.T
    return seen[:, :2] / seen[:, 2:] * width


def _best_fit(dials: list[Dial], width: int, height: int, tilted: bool) -> _Fit | None:
    """The best of three starts, which cover the 36 degrees between two marks."""
    fits = [_fit(dials, width, height, math.radians(start), tilted) for start in (-STEP / 3, 0, STEP / 3)]
    return max((fit for fit in fits if fit), key=lambda fit: fit.fitting - 6 * fit.error, default=None)


def _fit(dials: list[Dial], width: int, height: int, rotation: float, tilted: bool) -> _Fit | None:
    from scipy.optimize import least_squares  # takes half a second and is needed only here

    free = np.array([True, tilted, tilted, True] + [True] * 3 * len(dials))
    start = [0.0, 0.0, 0.0, rotation]
    for dial in dials:
        start += [*_corrected(dial.centre, start, width, height)[0], dial.radius]
    values = np.array(start)
    scale = np.array([0.1, 0.1, 0.1, 0.02] + [5.0] * 3 * len(dials))

    def whole(part: np.ndarray) -> np.ndarray:
        full = np.zeros(len(free))
        full[free] = part
        return full

    def positions(full: np.ndarray) -> list[np.ndarray]:
        """Marks seen from the centre of their dial."""
        circles = full[4:].reshape(-1, 3)
        return [_corrected(d.marks, full, width, height) - c[:2] for d, c in zip(dials, circles)]

    def errors(full: np.ndarray, angles: list[np.ndarray]) -> list[np.ndarray]:
        radii = full[6::3]
        return [
            seen - radius * np.column_stack([np.sin(angle), -np.cos(angle)])
            for seen, radius, angle in zip(positions(full), radii, angles)
        ]

    used = [np.ones(len(dial.marks), bool) for dial in dials]
    for attempt in range(5):
        angles = [
            np.radians(STEP * np.round(np.degrees(np.arctan2(p[:, 0], -p[:, 1])) / STEP)) for p in positions(values)
        ]

        def residuals(part: np.ndarray) -> np.ndarray:
            return np.concatenate([e[u] for e, u in zip(errors(whole(part), angles), used)]).ravel()

        try:
            solved = least_squares(residuals, values[free], x_scale=scale[free], loss="soft_l1", f_scale=1.5)
        except (ValueError, cv2.error):  # the values went astray
            return None
        values = whole(solved.x)
        limit = 6 if attempt < 2 else 4
        used = [np.hypot(*e.T) < limit for e in errors(values, angles)]
        if sum(u.sum() for u in used) < MIN_DIAL_MARKS:
            return None

    rest = residuals(values[free])
    if not np.isfinite(rest).all():
        return None
    spread = np.linalg.pinv(solved.jac.T @ solved.jac) * rest.var()
    return _Fit(
        *(float(v) for v in values[:4]),
        error=float(np.sqrt((rest**2).mean() * 2)),
        fitting=int(sum(u.sum() for u in used)),
        lens_deviation=math.sqrt(max(spread[0, 0], 0.0)),
    )


# ----- Direction -----


def _direction(image: np.ndarray, dials: list[Dial], fit: _Fit) -> tuple[list[int], bool]:
    """By how many steps the image can be turned further, and whether it is sure that this is a single one."""
    height, width = image.shape[:2]
    every = list(range(5))
    grey = cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    lines = cv2.createLineSegmentDetector().detect(grey)[0]
    if lines is None:
        return every, False
    lines = lines.reshape(-1, 4).astype(float)
    centres, radius = np.array([dial.centre for dial in dials]), float(np.median([dial.radius for dial in dials]))
    middle = (lines[:, :2] + lines[:, 2:]) / 2
    long_enough = np.hypot(*(lines[:, 2:] - lines[:, :2]).T) > 28
    distance = np.hypot(*(middle[:, None] - centres[None]).transpose(2, 0, 1)).min(axis=1)
    # Marks and needles say nothing about the direction, and edges far away are not on the meter
    near = (distance > 1.25 * radius) & (distance < 5 * radius)
    lines = lines[long_enough & near]
    if len(lines) < 3:
        return every, False
    way = _corrected(lines[:, 2:], fit, width, height) - _corrected(lines[:, :2], fit, width, height)
    # A long edge beside the meter must not outweigh the many short ones on it
    weight = np.minimum(np.hypot(*way.T), 1.2 * radius)
    angle = np.degrees(np.arctan2(way[:, 1], way[:, 0]))
    off = [np.abs((angle + STEP * step + 45) % 90 - 45) for step in every]
    support = [float((weight * np.exp(-((o / 1.5) ** 2) / 2)).sum()) for o in off]
    order = sorted(every, key=lambda step: -support[step])
    if support[order[0]] < MIN_SUPPORT * support[order[1]]:
        return every, False
    return order[:1], True
