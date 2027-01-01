"""A drawn meter with digits and dials, as a camera with a known lens, tilt and rotation sees it."""

import functools
import math

import cv2
import numpy as np

CENTRES = ((520, 60), (390, 320), (110, 430), (-190, 290))  # of the dials, from the middle of the face
RED, GREY = (40, 40, 200), (45, 45, 45)
RADIUS = 110
WHEEL = (60, 84)  # window of a digit wheel
INDICATOR = (-20, 130)


def wheel_centres(wheels: int) -> np.ndarray:
    """From the middle of the face."""
    return np.array([(-300 + 92 * i, -280) for i in range(wheels)], dtype=float)


@functools.lru_cache(maxsize=16)
def face(
    marks=10,
    dials=4,
    needle=RED,
    jitter=0.0,
    lines=True,
    size=2600,
    wheels=0,
    half=False,
    dark_needle=None,
    indicator=False,
) -> np.ndarray:
    """The meter itself, seen straight from the front.

    Args:
        wheels: digit wheels in windows, in place of plain figures. ``half``: the last one is between two digits.
        dark_needle: number of the dial whose needle is partly in the shade.
        indicator: with a leak indicator, a dark wheel.
    """
    random = np.random.default_rng(5)
    image = np.full((size, size, 3), 205, np.uint8)
    middle = np.array([size / 2 - 130, size / 2 - 60])

    def point(offset):
        return tuple(int(round(v)) for v in middle + offset)

    if wheels:
        text = {"fontFace": cv2.FONT_HERSHEY_SIMPLEX, "thickness": 7, "lineType": cv2.LINE_AA}
        cv2.putText(image, "90817264", point((-330, -400)), fontScale=2.6, color=GREY, **text)
        for number, centre in enumerate(wheel_centres(wheels)):
            window = np.full((WHEEL[1], WHEEL[0], 3), 125, np.uint8)
            turned = WHEEL[1] // 2 if half and number == wheels - 1 else 0
            for row, digit in ((66 - turned, number % 10), (66 - turned + WHEEL[1], (number + 1) % 10)):
                cv2.putText(window, str(digit), (9, row), fontScale=2.1, color=(25, 25, 25), **text)
            x, y = np.array(point(centre)) - (WHEEL[0] // 2, WHEEL[1] // 2)
            image[y : y + WHEEL[1], x : x + WHEEL[0]] = window
    if indicator:
        cv2.circle(image, point(INDICATOR), 80, (35, 35, 35), -1, cv2.LINE_AA)
    if lines:
        if not wheels:
            cv2.rectangle(image, point((-330, -340)), point((250, -190)), GREY, 5)
        for i, digit in enumerate("" if wheels else "012345"):
            cv2.putText(image, digit, point((-310 + 92 * i, -215)), cv2.FONT_HERSHEY_SIMPLEX, 3, GREY, 9, cv2.LINE_AA)
        for i, text in enumerate(("WATER METER", "Q3 = 4", "TEST")):
            cv2.putText(image, text, point((-420, -90 + 60 * i)), cv2.FONT_HERSHEY_SIMPLEX, 1.6, GREY, 5, cv2.LINE_AA)
    for number, centre in enumerate(CENTRES[:dials]):
        for mark in range(marks):
            angle = 2 * math.pi * mark / marks + random.normal(0, jitter)
            way = np.array([math.sin(angle), -math.cos(angle)])
            cv2.line(
                image, point(centre + way * (RADIUS - 11)), point(centre + way * (RADIUS + 11)), GREY, 7, cv2.LINE_AA
            )
        angle = 2 * math.pi * (0.13 + 0.27 * number)
        way = np.array([math.sin(angle), -math.cos(angle)])
        side = np.array([way[1], -way[0]])
        corners = [centre + way * 75, centre + side * 28 - way * 40, centre - side * 28 - way * 40]
        if needle:
            cv2.fillPoly(image, [np.array([point(c) for c in corners], np.int32)], needle, cv2.LINE_AA)
        if number == dark_needle:
            cv2.circle(image, point(centre + way * 12), 24, (30, 30, 45), -1, cv2.LINE_AA)
    return image


def _ways(points, lens, rotation, tilt_x, tilt_y, width, height):
    """Raw pixels to points on the face, from its middle."""
    camera = np.array([[width, 0, width / 2], [0, width, height / 2], [0, 0, 1.0]])
    flat = cv2.undistortPoints(np.float64(points).reshape(-1, 1, 2), camera, np.array([lens, 0, 0, 0, 0.0]))[:, 0]
    tilt, _ = cv2.Rodrigues(np.radians([tilt_x, tilt_y, 0.0]))
    c, s = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
    seen = np.column_stack([flat, np.ones(len(flat))]) @ (np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]) @ tilt).T
    return seen[:, :2] / seen[:, 2:]


def photo(lens=-0.15, rotation=0.0, tilt_x=0.0, tilt_y=0.0, size=(1600, 1200), zoom=1.0, **drawing) -> np.ndarray:
    """The raw image that these values correct."""
    width, height = size
    meter = face(**drawing)
    ys, xs = np.mgrid[:height, :width]
    ways = _ways(np.column_stack([xs.ravel(), ys.ravel()]), lens, rotation, tilt_x, tilt_y, width, height)
    scale = 1600 / zoom * width / max(size)  # the meter fills the longer side in every format
    where = (ways * scale + len(meter) / 2).astype(np.float32).reshape(height, width, 2)
    shrunk = cv2.GaussianBlur(meter, (0, 0), max(0.8, 800 / max(size)))
    return cv2.remap(shrunk, where[..., 0], where[..., 1], cv2.INTER_LINEAR, borderValue=(205, 205, 205))


def raw_points(offsets, lens=-0.15, rotation=0.0, tilt_x=0.0, tilt_y=0.0, size=(1600, 1200)) -> np.ndarray:
    """Where points of the face (from its middle) lie in the raw image."""
    width, height = size
    face_points = (np.float64(offsets).reshape(-1, 2) + (-130, -60)) / (1600 * width / max(size))
    tilt, _ = cv2.Rodrigues(np.radians([tilt_x, tilt_y, 0.0]))
    c, s = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
    flat = np.column_stack([face_points, np.ones(len(face_points))]) @ (
        np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]) @ tilt
    )
    flat = flat[:, :2] / flat[:, 2:]
    square = (flat**2).sum(axis=1, keepdims=True)
    return flat * (1 + lens * square) * width + (width / 2, height / 2)


def jpeg(image: np.ndarray, quality: int = 92) -> bytes:
    return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()
