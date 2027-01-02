"""Calibrated arrow detector (``inference.arrows_mode: calibrated``).

Reads each dial around its calibrated needle pivot and interpolates between the detected scale ticks
(see ``arrow_calibration``). The calibration is per ROI, so callers pass the ROI id (``image_id``).
Whenever a dial has no usable calibration -- no file, unknown/missing id, ROI edited or crop size
changed since calibrating -- it falls back to ``OpenCVArrowDetector`` with the same colour settings.
"""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

from watermeter.arrow_calibration import (
    DEFAULT_TIP_PERCENTILE,
    DialCalibration,
    _same_roi,
    load_calibration,
    load_picture,
    measure,
    needle_mask,
    value_min_for,
)
from watermeter.camera_position import Picture, get_camera_position
from watermeter.opencv_arrows import OpenCVArrowDetector, colour_settings, detect_color_mask
from watermeter.position_utils import DialDoubts

logger = logging.getLogger(__name__)

CALIBRATION_DIR = Path("/data")  # the calibration file is written by an API call: keep it inside /data
DEFAULT_CALIBRATION_FILE = "/data/arrow_calibration.json"
_CROP_SIZE_TOLERANCE = 2  # px
_RECALIBRATE_HINT = "calibrate the dials on the Calibration page"
_OUTDATED = {
    "question": "it is not clear whether the camera was moved",
    "moved": "the camera was moved",
    "shifted": "the picture has shifted",
    "settings": "rotation, lens or tilt were changed",
    "changing": "the reference image is not known yet",
}
_NAN_RESULT = {"class": "NaN", "confidence": 0.0}
# Less of the needle colour in a crop is print or noise: a needle covered 10 % and more of it, everything else below 1 %
MIN_NEEDLE_SHARE = 0.02
# Part of the needle that is too dark for the limit: up to 12 % in two views that were read well, 26 % and more in two
# that were not
MAX_CUT_OFF = 0.2


def calibration_path(config: dict) -> Path:
    """Resolved ``calibrated_arrows.calibration_file``; relative names live in CALIBRATION_DIR.

    Raises:
        ValueError: the path leaves CALIBRATION_DIR or is not a .json file.
    """
    cal_cfg = config.get("inference", {}).get("calibrated_arrows", {}) or {}
    name = str(cal_cfg.get("calibration_file", DEFAULT_CALIBRATION_FILE))
    resolved = (CALIBRATION_DIR / name).resolve()  # an absolute name replaces the base
    if not resolved.is_relative_to(CALIBRATION_DIR.resolve()) or resolved.suffix != ".json":
        raise ValueError(f"calibration_file must be a .json file inside {CALIBRATION_DIR}: {name}")
    return resolved


def analog_rois_from_config(config: dict) -> dict[str, dict] | None:
    """{"analog_1": roi, ...} in whole-image mode; None with separately fetched images (no ROIs)."""
    if config.get("images", {}).get("process_separate", False):
        return None
    analog_rois = config.get("detection", {}).get("analogs", {}).get("rois", [])
    # Only the geometry: the result is part of /api/status, and a YAML alias could add any other config value
    keys = ("x", "y", "width", "height")
    return {f"analog_{i + 1}": {k: r[k] for k in keys if k in r} for i, r in enumerate(analog_rois)}


def outdated_because(doc: dict | None, config: dict) -> str:
    """Why the calibration in the file does not belong to the present picture, see CameraPosition.mismatch."""
    camera = get_camera_position()
    return camera.mismatch(Picture.from_dict((doc or {}).get("picture")), camera.picture(config))


def matching_dial(raw: dict | None, crop: np.ndarray, roi: dict | None) -> DialCalibration | None:
    """The stored calibration of a dial, or None if it does not belong to this crop and ROI."""
    if not raw:
        return None
    dial = DialCalibration.from_dict(raw)
    height, width = crop.shape[:2]
    if roi is not None and not _same_roi(dial.roi, roi):
        return None
    if any(abs(a - b) > _CROP_SIZE_TOLERANCE for a, b in zip((width, height), dial.crop_size)):
        return None
    return dial


def lacks_needle(
    crop: np.ndarray, hue_ranges=None, saturation_min: int = 50, value_min: int | None = None, needle=None
) -> bool:
    """Whether hardly anything in the crop has the needle colour. A value read from it means nothing.

    Without a set ``value_min`` only the largest spot counts: a low limit also admits scattered print and dirt.
    ``needle`` is the ``needle_mask`` of the crop, if it is known already.
    """
    if value_min is not None:
        found = detect_color_mask(crop, hue_ranges, saturation_min, value_min) > 0
    else:
        found = needle_mask(crop, hue_ranges, saturation_min) if needle is None else needle
    return float(np.mean(found)) < MIN_NEEDLE_SHARE


def cuts_off_needle(crop: np.ndarray, dial: DialCalibration, inference_cfg: dict) -> bool:
    """Whether the fixed limit of a calibration removes a good part of the needle, which a new one would avoid."""
    color = colour_settings(inference_cfg)
    if color.pop("value_min") is not None or dial.value_min is None:
        return False
    whole = np.count_nonzero(needle_mask(crop, **color))
    left = np.count_nonzero(needle_mask(crop, **color, value_min=dial.value_min))
    return whole > 0 and left <= (1 - MAX_CUT_OFF) * whole


def dial_doubts(config: dict, detector: object, progress: str = "") -> DialDoubts:
    """Without doubts for every other mode, and with separately fetched images, which cannot be calibrated."""
    rois = analog_rois_from_config(config)
    if not rois or not isinstance(detector, CalibratedArrowDetector):
        return DialDoubts()
    calibrated, no_needle = detector.calibrated_ids, detector.no_needle_ids
    # Not what the last reading found: the owner may have changed something since
    outdated = detector.outdated_for(get_camera_position().picture(config)) if detector.has_dials else ""
    return DialDoubts(
        tuple(rid for rid in rois if outdated or rid not in calibrated),
        tuple(rid for rid in rois if rid in no_needle),
        progress,
        outdated=outdated,
    )


def compare_readings(crop: np.ndarray, dial: DialCalibration | None, inference_cfg: dict) -> dict:
    """Value and angle of a dial as measured around the crop centre, and as corrected by its calibration."""

    def entry(value):
        # value 10 is a full turn, 0 is at the top
        return None if value is None else {"value": round(value, 2) % 10.0, "angle": round(value * 36.0, 1) % 360.0}

    settings = colour_settings(inference_cfg)
    corrected = None
    if dial is not None:
        settings["value_min"] = value_min_for(dial, settings["value_min"])
        calibrated = inference_cfg.get("calibrated_arrows", {}) or {}
        tip = calibrated.get("tip_percentile", DEFAULT_TIP_PERCENTILE)
        corrected = measure(needle_mask(crop, **settings), dial, tip)[0]
    return {"measured": entry(OpenCVArrowDetector(**settings)._detect(crop)[0]), "corrected": entry(corrected)}


class CalibratedArrowDetector:
    """Same predict interface as ``OpenCVArrowDetector``, plus an optional ``image_id``."""

    def __init__(
        self,
        calibrations: dict[str, DialCalibration],
        rois: dict[str, dict] | None = None,
        hue_ranges: list[list[int]] | None = None,
        saturation_min: int = 50,
        value_min: int | None = None,
        tip_percentile: float = DEFAULT_TIP_PERCENTILE,
        made_for: Picture | None = None,
    ):
        self._made_for = made_for or Picture()
        self._outdated = ""
        self.hue_ranges = hue_ranges
        self.saturation_min = saturation_min
        self.value_min = value_min
        self.tip_percentile = tip_percentile
        self._fallback = OpenCVArrowDetector(hue_ranges, saturation_min, value_min)
        self._warned: set = set()
        self._no_needle: frozenset[str] = frozenset()
        self._dials: dict[str, DialCalibration] = dict(calibrations)
        self._rois: dict[str, dict] | None = None
        self.set_rois(rois)

    def set_rois(self, rois: dict[str, dict] | None) -> None:
        """Current analog ROIs (normalised); a dial whose ROI changed since calibrating falls back to opencv.

        ``None`` (separate-image mode) disables the check. The service calls this before every reading
        because the ROI wizard edits the config without reloading the inference backend.
        """
        self._rois = {rid: dict(r) for rid, r in rois.items()} if rois is not None else None
        for rid in self._dials:
            if self._is_stale(rid):
                self._warn_once(
                    f"roi:{rid}", f"Arrow calibration for {rid} is stale (ROI changed) -- {_RECALIBRATE_HINT}"
                )

    def outdated_for(self, picture: Picture) -> str:
        """Why the calibration does not belong to this picture, see CameraPosition.mismatch."""
        return get_camera_position().mismatch(self._made_for, picture)

    def set_picture(self, picture: Picture | None) -> None:
        """What the following images show. None (separate images) disables the check, like ``set_rois``."""
        self._outdated = self.outdated_for(picture) if picture is not None and self._dials else ""
        if self._outdated:
            reason = _OUTDATED[self._outdated]
            self._warn_once(f"picture:{reason}", f"Arrow calibration is not used: {reason} -- {_RECALIBRATE_HINT}")

    def _is_stale(self, rid: str) -> bool:
        if self._outdated:
            return True
        return self._rois is not None and rid in self._rois and not _same_roi(self._dials[rid].roi, self._rois[rid])

    @classmethod
    def from_config(cls, config: dict) -> "CalibratedArrowDetector":
        inference_cfg = config.get("inference", {})
        cal_cfg = inference_cfg.get("calibrated_arrows", {}) or {}
        try:
            path = calibration_path(config)
            calibrations = load_calibration(path)
        except FileNotFoundError:
            logger.warning(f"No arrow calibration at {path} -- using opencv arrows until you {_RECALIBRATE_HINT}")
            calibrations = {}
        except Exception as e:
            logger.warning(f"Arrow calibration unusable ({e}) -- using opencv arrows")
            calibrations = {}
        rois = analog_rois_from_config(config)
        detector = cls(
            calibrations,
            rois=rois,
            **colour_settings(inference_cfg),
            tip_percentile=cal_cfg.get("tip_percentile", DEFAULT_TIP_PERCENTILE),
            made_for=load_picture(path) if calibrations else None,
        )
        detector.set_picture(get_camera_position().picture(config) if rois is not None else None)
        logger.info(f"Calibrated arrows: dial(s) {detector.calibrated_ids} calibrated")
        return detector

    @property
    def calibrated_ids(self) -> list[str]:
        """Dials with a calibration that matches the current ROIs."""
        return sorted(rid for rid in self._dials if not self._is_stale(rid))

    @property
    def has_dials(self) -> bool:
        """Whether there is a calibration at all, fitting or not."""
        return bool(self._dials)

    @property
    def no_needle_ids(self) -> frozenset[str]:
        """Dials whose last crop had hardly any needle colour."""
        return self._no_needle

    def _warn_once(self, key: str, msg: str) -> None:
        if key not in self._warned:
            self._warned.add(key)
            logger.warning(msg)

    def _fallback_result(self, image: np.ndarray) -> dict:
        value, confidence = self._fallback._detect(image)
        if value is None:
            return dict(_NAN_RESULT)
        return {"class": str(value), "confidence": confidence}

    def _usable_dial(self, image: np.ndarray, image_id: str | None) -> DialCalibration | None:
        """The calibration of the dial, or None if it has none that fits this image. Warns once about the reason."""
        dial = self._dials.get(image_id) if image_id else None
        if dial is None:
            self._warn_once(f"nocal:{image_id}", f"No arrow calibration for {image_id!r} -- using opencv arrows")
            return None
        if self._is_stale(image_id):
            return None  # warned in set_rois or set_picture
        h, w = image.shape[:2]
        cw, ch = dial.crop_size
        if abs(w - cw) > _CROP_SIZE_TOLERANCE or abs(h - ch) > _CROP_SIZE_TOLERANCE:
            self._warn_once(
                f"size:{image_id}",
                f"Arrow calibration for {image_id} is stale (crop {w}x{h}, calibrated {cw}x{ch}) -- "
                f"using opencv arrows; {_RECALIBRATE_HINT}",
            )
            return None
        return dial

    def _predict_image(self, image: np.ndarray, image_id: str | None) -> dict:
        dial = self._usable_dial(image, image_id)
        value_min = self.value_min if dial is None else value_min_for(dial, self.value_min)
        mask = None if dial is None else needle_mask(image, self.hue_ranges, self.saturation_min, value_min)
        if image_id:
            missing = lacks_needle(image, self.hue_ranges, self.saturation_min, value_min, mask)
            self._no_needle = self._no_needle | {image_id} if missing else self._no_needle - {image_id}
        if dial is None:
            return self._fallback_result(image)
        value, confidence = measure(mask, dial, self.tip_percentile)
        if value is None:
            logger.warning(f"Calibrated arrows: no needle pixels found for {image_id}")
            return dict(_NAN_RESULT)
        value = round(value, 4) % 10.0
        return {"class": f"{round(value, 2) % 10.0:.2f}", "confidence": confidence, "value": value}

    def predict(self, image_path, image_id: str | None = None) -> dict:
        image = cv2.imread(str(image_path))
        if image is None:
            logger.warning("Calibrated arrows: failed to read %s", image_path)
            return dict(_NAN_RESULT)
        return self._predict_image(image, image_id)

    def predict_detailed(self, image_path, top_k: int = 3, image_id: str | None = None) -> list[dict]:
        return [self.predict(image_path, image_id=image_id)]

    def predict_from_bytes(self, image_bytes: bytes, image_id: str | None = None) -> dict:
        image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            logger.warning("Calibrated arrows: failed to decode image")
            return dict(_NAN_RESULT)
        return self._predict_image(image, image_id)

    def predict_detailed_from_bytes(self, image_bytes: bytes, top_k: int = 3, image_id: str | None = None) -> list:
        """Single-element list (no top-K for geometric detection)."""
        return [self.predict_from_bytes(image_bytes, image_id=image_id)]
