"""Finds digits, dials and markers in a corrected image of the meter.

Digits are found by the windows of their wheels, so it does not matter what the wheels show. Dials are found by their
scale marks. Markers are two printed details that stand alone in the image.

Pure calculation: nothing is read from or written to the config. All distances are pixels of an image whose longer side
is ``SIZE``. The limits and where they come from are in the design of the change "find-regions" (D2 to D5).
"""

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

import cv2
import numpy as np

from .opencv_arrows import detect_color_mask
from .picture_geometry import Geometry
from .view_suggestion import SIZE, STEP, Dial, NeedleColour, _dials, _needles, _scaled, _strokes

# Digits
SURROUNDINGS = 177  # side of the square that gives the brightness of the face
LEVELS = (0.9, 0.85, 0.8, 0.75, 0.7, 0.65, 0.6, 0.55)  # of the brightness of the face
MIN_FILLED = 0.82  # share of its rectangle that a window fills
MIN_WHEELS, MAX_WHEELS = 3, 8
MIN_FURTHER = 0.32  # weakest side of one more window, against those of the row
MIN_DROP = 0.08  # of the brightness at the sides of a window
MIN_FIGURE = 0.1  # how much darker something in a window is than its ground
MAX_OTHER_WINDOWS = 2
# Dials
MIN_PLACES = 6  # of the ten places of a scale that have a mark
MIN_DIAL_PLACES = 5  # at a dial that was found by its needle
# Sizes of the boxes
DIGIT_BOX = (1.15, 1.1)  # of the window
DIAL_BOX = 2.2  # of the radius of the marks
MARKER_BOX = (130, 95)
# Markers
FAR_APART = 600
FACE_MARGIN = 2.2  # radii of a dial around digits and dials
CANDIDATES = 14
MIN_CONTRAST = 0.3  # between print and face
MIN_MARKER_SCORE = 0.15  # 0.5 is the best


class Wheels(NamedTuple):
    """A level row of digit wheels: centres from left to right (n x 2) and the size of a window."""

    centres: np.ndarray
    width: float
    height: float

    @property
    def step(self) -> float:
        return float((self.centres[-1, 0] - self.centres[0, 0]) / (len(self.centres) - 1))


@dataclass(frozen=True)
class Regions:
    """Boxes as shares of the corrected image. Digits from left to right, dials in the suggested order."""

    digits: list[dict] = field(default_factory=list)
    dials: list[dict] = field(default_factory=list)
    markers: list[dict] = field(default_factory=list)


def find_regions(
    image: np.ndarray,
    geometry: Geometry,
    colour: NeedleColour,
    with_dials: bool = True,
    earlier_dials: Sequence[Sequence[float]] = (),
) -> Regions:
    """Search a corrected image.

    Args:
        image: corrected, BGR.
        geometry: how it was corrected.
        with_dials: False if the correction is not known to be right. Then only digits and markers are searched.
        earlier_dials: centres of the saved dials in the order of their names, in pixels of any image of this meter.
    """
    even, back = _evened(image, geometry)
    factor = max(even.shape[:2]) / SIZE
    even = _scaled(even)
    height, width = image.shape[:2]

    def box(centre: np.ndarray, w: float, h: float) -> dict | None:
        x, y = (float(v) for v in back(np.asarray(centre, dtype=float) * factor))
        # Width and height of the box in the corrected image
        w, h = (float(np.hypot(*back.matrix[:, i])) * side * factor for i, side in enumerate((w, h)))
        low = max(0.0, (x - w / 2) / width), max(0.0, (y - h / 2) / height)
        high = min(1.0, (x + w / 2) / width), min(1.0, (y + h / 2) / height)
        sides = round(high[0] - low[0], 4), round(high[1] - low[1], 4)
        if min(sides) < 0.01:  # too small to be saved, or outside
            return None
        return {"x": round(low[0], 4), "y": round(low[1], 4), "width": sides[0], "height": sides[1]}

    wheels = find_wheels(even)
    dials = find_dials(even, colour) if with_dials else []
    dials = [dials[i] for i in dial_order(np.array([dial.centre for dial in dials]), earlier_dials)]
    boxes = Regions(
        [box(c, DIGIT_BOX[0] * wheels.width, DIGIT_BOX[1] * wheels.height) for c in wheels.centres] if wheels else [],
        [box(dial.centre, DIAL_BOX * dial.radius, DIAL_BOX * dial.radius) for dial in dials],
        [box(centre, *MARKER_BOX) for centre in find_markers(even, wheels, dials)],
    )
    return Regions(*([b for b in kind if b] for kind in (boxes.digits, boxes.dials, boxes.markers)))


def match(
    saved: Sequence[Mapping], found: Sequence[Mapping], limit: float, step: float | None = None
) -> list[int] | None:
    """Which found box lies on each saved one, or None if one of them has none of its own.

    ``limit`` is the largest distance of the centres. Its unit is the size of the saved box, for the horizontal part
    instead ``step`` if it is given, a share of the width of the image.
    """
    if not saved or len(found) < len(saved):
        return None
    taken: list[int] = []
    for region in saved:
        off = [
            math.hypot(
                (other["x"] + other["width"] / 2 - region["x"] - region["width"] / 2) / (step or region["width"]),
                (other["y"] + other["height"] / 2 - region["y"] - region["height"] / 2) / region["height"],
            )
            for other in found
        ]
        nearest = int(np.argmin(off))
        if not off[nearest] <= limit or nearest in taken:
            return None
        taken.append(nearest)
    return taken


class _Back(NamedTuple):
    """From the image with equal proportions to the corrected one."""

    matrix: np.ndarray
    offset: np.ndarray

    def __call__(self, point: np.ndarray) -> np.ndarray:
        return self.matrix @ (point - self.offset)


def _evened(image: np.ndarray, geometry: Geometry) -> tuple[np.ndarray, _Back]:
    """The image in equal proportions. Mostly it has them already, then it is the same one."""
    matrix = geometry.evening
    if np.abs(matrix - np.eye(2)).max() < 0.005:
        return image, _Back(np.eye(2), np.zeros(2))
    height, width = image.shape[:2]
    corners = np.array([[0, 0], [width, 0], [width, height], [0, height]]) @ matrix.T
    low = corners.min(axis=0)
    size = [int(v) for v in np.ceil(corners.max(axis=0) - low)]
    return cv2.warpAffine(image, np.column_stack([matrix, -low]), size), _Back(np.linalg.inv(matrix), -low)


# ----- Digits -----


def find_wheels(image: np.ndarray) -> Wheels | None:
    """The row of digit wheels in an image of ``SIZE``, or None if there is no clear one."""
    light = _against_face(image)
    windows = _windows(light)
    row = _longest_row(windows)
    if row is None:
        return None
    width, height = float(np.median(row[:, 2])), float(np.median(row[:, 3]))
    drops = [_weakest_side(light, centre, width, height, 8) for centre in row[:, :2]]
    usual = float(np.median(drops))
    if usual < MIN_DROP:
        return None

    centres = list(row[:, :2])
    for right in (True, False):
        while len(centres) <= MAX_WHEELS:
            step = (centres[-1] - centres[0]) / (len(centres) - 1)
            place = centres[-1] + step if right else centres[0] - step
            if _weakest_side(light, place, width, height, int(0.12 * step[0])) < MIN_FURTHER * usual:
                break
            centres = [*centres, place] if right else [place, *centres]
    if len(centres) > MAX_WHEELS:
        return None

    wheels = Wheels(np.array(centres), width, height)
    if min(_figure(light, centre, wheels) for centre in centres) < MIN_FIGURE:
        return None
    if _windows_elsewhere(windows, wheels) > MAX_OTHER_WINDOWS:  # a tiled wall or a table
        return None
    return wheels


def _against_face(image: np.ndarray) -> np.ndarray:
    """Brightness as a share of that of the surrounding face, so that light from one side does not matter."""
    grey = cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    face = cv2.morphologyEx(grey, cv2.MORPH_CLOSE, np.ones((SURROUNDINGS, SURROUNDINGS), np.uint8))
    return grey / np.maximum(face.astype(np.float32), 12)


def _windows(light: np.ndarray) -> np.ndarray:
    """Dark rectangles that can be the window of a wheel: centre, width, height, filled share (n x 5)."""
    found = []
    for level in LEVELS:
        dark = cv2.morphologyEx((light < level).astype(np.uint8), cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
        _, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
        for i, (x, y, w, h, _area) in enumerate(stats):
            if i == 0 or not (30 < h < 220 and 0.35 < w / h < 1.3):
                continue
            part = (labels[y : y + h, x : x + w] == i).astype(np.uint8)
            outlines, _ = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            filled = max(cv2.contourArea(outline) for outline in outlines) / ((w - 1) * (h - 1))
            if filled > MIN_FILLED:
                found.append((x + w / 2, y + h / 2, w, h, filled))
    return np.array(found, dtype=float).reshape(-1, 5)


def _longest_row(windows: np.ndarray) -> np.ndarray | None:
    """Windows of one size in a level row with one distance, from left to right."""
    best, result = 0.0, None
    for a, b in itertools.permutations(range(len(windows)), 2):
        first, second = windows[a], windows[b]
        step, width, height = second[0] - first[0], first[2], first[3]
        like = (np.abs(windows[:, 3] / height - 1) <= 0.12) & (np.abs(windows[:, 2] / width - 1) <= 0.2)
        if not (1.05 * width < step < 2.5 * width and abs(second[1] - first[1]) < 0.08 * step and like[b]):
            continue
        row = [a, b]
        while len(row) <= MAX_WHEELS + 1:
            place = windows[row[-1], :2] + (windows[row[-1], :2] - first[:2]) / (len(row) - 1)
            off = np.where(like, np.hypot(*(windows[:, :2] - place).T), np.inf)
            nearest = int(off.argmin())
            if off[nearest] >= 0.1 * step:
                break
            row.append(nearest)
        if len(row) < MIN_WHEELS:
            continue
        members = windows[row]
        uneven = members[:, 3].std() / height + members[:, 2].std() / width + np.diff(members[:, 0]).std() / step
        score = len(row) - 2 * uneven + 0.3 * members[:, 4].mean()
        if score > best:
            best, result = score, members
    return result


def _weakest_side(light: np.ndarray, centre: np.ndarray, width: float, height: float, slack: int) -> float:
    """How much the brightness drops over the edge of a window, at the side where it drops least.

    Each side is looked for up to ``slack`` pixels from its place. -1 if it is outside the image.
    """
    left, top = centre[0] - width / 2, centre[1] - height / 2
    rows = top + 0.15 * height, top + 0.85 * height
    columns = left + 0.15 * width, left + 0.85 * width

    def strip(x: tuple[float, float], y: tuple[float, float]) -> np.ndarray | None:
        x0, x1, y0, y1 = (int(round(v)) for v in (*x, *y))
        inside = x0 >= 0 and y0 >= 0 and x1 <= light.shape[1] and y1 <= light.shape[0]
        return light[y0:y1, x0:x1] if inside and x1 > x0 and y1 > y0 else None

    weakest = np.inf
    for edge, outwards, upright in (
        (left, -1, True),
        (left + width, 1, True),
        (top, -1, False),
        (top + height, 1, False),
    ):
        drop = -1.0
        for shift in range(-slack, slack + 1, 2):
            near = [sorted((edge + shift + way * 3, edge + shift + way * 9)) for way in (outwards, -outwards)]
            outer, inner = (strip(n, rows) if upright else strip(columns, n) for n in near)
            if outer is not None and inner is not None:
                drop = max(drop, float(np.percentile(outer, 30) - np.percentile(inner, 70)))  # along the whole side
        weakest = min(weakest, drop)
    return weakest


def _figure(light: np.ndarray, centre: np.ndarray, wheels: Wheels) -> float:
    """How much darker the figure in a window is than the ground beside it."""
    (x, y), w, h = centre, 0.38 * wheels.width, 0.38 * wheels.height
    part = light[int(y - h) : int(y + h), int(x - w) : int(x + w)]
    return float(np.percentile(part, 80) - np.percentile(part, 8)) if part.size else 0.0


def _windows_elsewhere(windows: np.ndarray, wheels: Wheels) -> int:
    """Windows of the same size above or below the row."""
    like = (np.abs(windows[:, 2] / wheels.width - 1) < 0.2) & (np.abs(windows[:, 3] / wheels.height - 1) < 0.12)
    away = np.abs(windows[:, 1] - wheels.centres[:, 1].mean()) > 0.7 * wheels.height
    return len({(round(x / wheels.step), round(y / wheels.step)) for x, y in windows[like & away, :2]})


# ----- Dials -----


def find_dials(image: np.ndarray, colour: NeedleColour) -> list[Dial]:
    """Dials in a corrected image of ``SIZE``. The marks of each stand at multiples of 36 degrees."""
    colour = colour.for_picture(image)
    strokes = _strokes(image, colour)
    dials = _dials(image, _needles(image, colour), colour)
    usual = float(np.median([dial.radius for dial in dials])) if dials else 0.0
    dials = [_fitted(strokes, dial, usual) for dial in dials]
    if len(dials) >= 2:
        missed = _missed_dials(image, colour, strokes, dials)
        dials += [_fitted(strokes, dial, dial.radius) for dial in missed]
    return dials


def _missed_dials(image: np.ndarray, colour: NeedleColour, strokes: np.ndarray, dials: list[Dial]) -> list[Dial]:
    """Dials whose needle is partly too dark to be recognised. Their scale has the size of the others."""
    radius = float(np.median([dial.radius for dial in dials]))
    mask = cv2.morphologyEx(detect_color_mask(image, *colour), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    _, _, stats, middles = cv2.connectedComponentsWithStats(mask)
    found: list[Dial] = []
    for i in np.argsort(-stats[1:, 4])[:12] + 1:
        spot = middles[i]
        if stats[i, 4] < 0.1 * radius**2:
            break
        if any(np.hypot(*(spot - dial.centre)) < radius for dial in (*dials, *found)):
            continue
        near = strokes[np.hypot(*(strokes[:, :2] - spot).T) < 1.7 * radius]
        best, result = (MIN_PLACES - 1, 0.0), None
        for dx, dy in itertools.product(np.arange(-0.5, 0.51, 0.05) * radius, repeat=2):
            centre = spot + (dx, dy)
            place, way, distance, points_in = _places(near, centre)
            turn = np.abs(np.degrees(np.arctan2(way[:, 0], -way[:, 1])) - STEP * place)
            on = points_in & (np.abs(distance / radius - 1) < 0.06) & (turn < 5)
            if not on.any():
                continue
            score = len(set(place[on] % 10)), -float(np.abs(distance[on] / radius - 1).mean())
            if score > best:
                best, result = score, Dial(near[on, :2], centre, radius)
        if result:
            found.append(result)
    return found


def _places(strokes: np.ndarray, centre: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Nearest place on the scale, way and distance from the centre, and whether the stroke points to it."""
    way = strokes[:, :2] - centre
    distance = np.maximum(np.hypot(*way.T), 1.0)
    points_in = np.abs(way[:, 0] * strokes[:, 3] - way[:, 1] * strokes[:, 2]) / distance < 0.22
    return np.round(np.degrees(np.arctan2(way[:, 0], -way[:, 1])) / STEP), way, distance, points_in


def _fitted(strokes: np.ndarray, dial: Dial, usual: float) -> Dial:
    """Centre and radius from the marks at their ten angles. They are more exact than a circle through the marks."""
    near = strokes[np.hypot(*(strokes[:, :2] - dial.centre).T) < 1.6 * usual]
    best, result = (MIN_DIAL_PLACES - 1, 0.0), dial
    for start in {dial.radius, usual}:
        for dx, dy in itertools.product(np.arange(-0.3, 0.31, 0.1) * start, repeat=2):
            x, y, radius = *(dial.centre + (dx, dy)), start
            for attempt in range(4):
                place, way, _, points_in = _places(near, np.array([x, y]))
                angle = np.radians(STEP * place)
                target = np.column_stack([np.sin(angle), -np.cos(angle)])
                off = np.hypot(*(way - radius * target).T)
                on = points_in & (off < (0.1 if attempt < 2 else 0.06) * start)
                if on.sum() < MIN_DIAL_PLACES:
                    break
                ones, zeros = np.ones(on.sum()), np.zeros(on.sum())
                rows = np.column_stack([np.r_[ones, zeros], np.r_[zeros, ones], target[on].T.ravel()])
                x, y, radius = np.linalg.lstsq(rows, near[on, :2].T.ravel(), rcond=None)[0]
            else:
                score = len(set(place[on] % 10)), -float(np.sqrt((off[on] ** 2).mean()))
                if score > best:
                    best, result = score, Dial(near[on, :2], np.array([x, y]), float(radius))
    return result


def dial_order(centres: np.ndarray, earlier: Sequence[Sequence[float]] = ()) -> list[int]:
    """Suggested order of the dials from A1 on.

    As saved before if the arrangement is the same. Otherwise clockwise, starting after the largest gap, or from left to
    right if they stand in a line.
    """
    number = len(centres)
    if number < 2:
        return list(range(number))
    known = _as_before(centres, np.asarray(earlier, dtype=float)) if len(earlier) == number else None
    if known:
        return known
    way = centres - centres.mean(axis=0)
    _, spread, axes = np.linalg.svd(way, full_matrices=False)
    if spread[1] < 0.15 * spread[0]:
        along = axes[0] * np.sign(axes[0][np.abs(axes[0]).argmax()])
        return [int(i) for i in np.argsort(way @ along)]
    angle = np.degrees(np.arctan2(way[:, 1], way[:, 0])) % 360
    around = np.argsort(angle)
    gaps = (np.roll(angle[around], -1) - angle[around]) % 360
    return [int(i) for i in np.roll(around, -int(gaps.argmax()) - 1)]


def _as_before(centres: np.ndarray, earlier: np.ndarray) -> list[int] | None:
    """The order in which the dials have the arrangement of earlier ones, after shift and scale are removed."""
    if len(centres) > 6:
        return None

    def normal(points: np.ndarray) -> np.ndarray:
        way = points - points.mean(axis=0)
        return way / max(float(np.sqrt((way**2).sum(axis=1).mean())), 1e-9)

    new, old = normal(centres), normal(earlier)
    apart = np.hypot(*(old[:, None] - old[None]).transpose(2, 0, 1)) + 1e9 * np.eye(len(old))
    off = np.hypot(*(new[:, None] - old[None]).transpose(2, 0, 1))  # dial, name
    worst, order = min(
        (max(off[dial, name] for name, dial in enumerate(order)), order)
        for order in itertools.permutations(range(len(new)))
    )
    return list(order) if worst < 0.3 * apart.min() else None


# ----- Markers -----


def find_markers(image: np.ndarray, wheels: Wheels | None, dials: list[Dial]) -> list[np.ndarray]:
    """Centres of two printed details that stand alone in the image, far apart. Empty if there is no good pair."""
    parts = [dial.centre for dial in dials] + (list(wheels.centres) if wheels else [])
    if not parts:
        return []
    radius = float(np.median([dial.radius for dial in dials])) if dials else 0.75 * wheels.height
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    light = _against_face(image)
    unusable = _unusable(image, grey, light, wheels, dials)
    texture = cv2.cornerMinEigenVal(cv2.GaussianBlur(grey, (3, 3), 0), 9)
    texture = np.minimum(texture, np.percentile(texture, 99)).astype(np.float64)
    w, h = MARKER_BOX
    ys, xs = np.mgrid[0 : image.shape[0] - h : 20, 0 : image.shape[1] - w : 20].reshape(2, -1)

    def total(values: np.ndarray) -> np.ndarray:
        table = cv2.integral(values)
        return table[ys + h, xs + w] - table[ys, xs + w] - table[ys + h, xs] + table[ys, xs]

    face = cv2.convexHull(np.array(parts, dtype=np.float32))
    amount, free = total(texture), total(unusable) == 0
    chosen: list[tuple[int, int]] = []
    for i in np.argsort(-amount):
        x, y = int(xs[i]), int(ys[i])
        if not free[i] or any(abs(x - a) <= 0.6 * w and abs(y - b) <= 0.6 * h for a, b in chosen):
            continue
        if cv2.pointPolygonTest(face, (x + w / 2, y + h / 2), True) < -FACE_MARGIN * radius:
            continue
        low, high = np.percentile(light[y : y + h, x : x + w], (10, 90))
        if high - low < MIN_CONTRAST:  # an empty place differs from every other one, too
            continue
        chosen.append((x, y))
        if len(chosen) == CANDIDATES:
            break

    alone = [_alone(grey, x, y) for x, y in chosen]
    best, result = MIN_MARKER_SCORE, []
    for a, b in itertools.combinations(range(len(chosen)), 2):
        apart = math.hypot(chosen[a][0] - chosen[b][0], chosen[a][1] - chosen[b][1])
        score = min(alone[a], alone[b], 0.5) * min(1.0, apart / FAR_APART)
        if score > best:
            best, result = score, [np.array(chosen[i]) + (w / 2, h / 2) for i in (a, b)]
    return result


def _alone(grey: np.ndarray, x: int, y: int) -> float:
    """How different the most similar other place in the image is, from 0 (the same) to 1."""
    w, h = MARKER_BOX
    likeness = cv2.matchTemplate(grey, grey[y : y + h, x : x + w], cv2.TM_CCOEFF_NORMED)
    likeness[max(0, y - h // 2) : y + h // 2, max(0, x - w // 2) : x + w // 2] = -1
    return 1 - float(likeness.max())


def _unusable(
    image: np.ndarray, grey: np.ndarray, light: np.ndarray, wheels: Wheels | None, dials: list[Dial]
) -> np.ndarray:
    """Where no marker may be: what moves, what shines, and the border of the image."""
    picture = cv2.erode((grey > 8).astype(np.uint8), np.ones((9, 9)), borderValue=0)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    coloured = ((hsv[..., 1] > 110) & (hsv[..., 2] > 60)).astype(np.uint8)
    coloured = cv2.morphologyEx(coloured, cv2.MORPH_OPEN, np.ones((15, 15), np.uint8))  # specks of the compression
    bad = ((picture == 0) | (grey > 225) | (coloured > 0)).astype(np.uint8)
    # A leak indicator turns, which one image does not show. It is a dark area larger than any print
    round_shape = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (41, 41))
    solid = cv2.morphologyEx((light < 0.6).astype(np.uint8), cv2.MORPH_OPEN, round_shape)
    bad |= cv2.dilate(solid, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (61, 61)))
    bad = cv2.dilate(bad, np.ones((15, 15)))
    for dial in dials:
        cv2.circle(bad, [int(v) for v in dial.centre], int(1.3 * dial.radius), 1, -1)
    if wheels:
        low = wheels.centres.min(axis=0) - (wheels.step, 0.9 * wheels.height)
        high = wheels.centres.max(axis=0) + (wheels.step, 0.9 * wheels.height)
        cv2.rectangle(bad, [int(v) for v in low], [int(v) for v in high], 1, -1)
    return bad
