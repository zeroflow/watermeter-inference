import copy
import json
import logging
import re
from pathlib import Path

import cv2
import numpy as np
import openvino as ov

from watermeter.calibrated_arrows import CalibratedArrowDetector
from watermeter.dial_confidence import shift_confidence, shifted_copies
from watermeter.opencv_arrows import OpenCVArrowDetector
from watermeter.recognition import HANG_S, WAIT_S, ModelLock

logger = logging.getLogger(__name__)


# A digit counts as read if it has this share of all digits, without NAN, and at least this probability of its own.
# A turning wheel takes probability away from its digit, but gives it to NAN and not to other digits.
MIN_DIGIT_SHARE = 0.8
MIN_DIGIT_PROBABILITY = 0.1


def clear_digit(classes, probs) -> str | None:
    """The digit that the model clearly prefers to every other digit, or None."""
    digits = [i for i, cls in enumerate(classes) if cls != "NAN"]
    best = max(digits, key=lambda i: probs[i])
    share = probs[best] / max(sum(probs[i] for i in digits), 1e-12)
    clear = share >= MIN_DIGIT_SHARE and probs[best] >= MIN_DIGIT_PROBABILITY
    return classes[best] if clear else None


def arrow_bin_width(classes) -> float | None:
    """Spacing of discrete arrow classes (1.0 for c10, 0.1 for c100); None if not numeric.

    Discrete arrow labels are floored at training time, so class ``k`` covers ``[k, k + bin_width)``.
    """
    values = []
    for cls in classes:
        try:
            values.append(float(cls))
        except (TypeError, ValueError):
            continue
    values = sorted(set(values))
    gaps = [b - a for a, b in zip(values, values[1:]) if b > a]
    if not gaps:
        return None
    return round(min(gaps), 6)


class Classifier:
    def __init__(self, model_path, classes, resolution, label_config_tag, device="GPU", bin_width=None):
        core = ov.Core()
        model = core.read_model(model_path)
        self.compiled = core.compile_model(model, device)
        self.classes = classes
        self.resolution = resolution
        self.label_config_tag = label_config_tag
        self.model_path = model_path
        # Discrete arrow classifiers: width of the floored class bin (see arrow_bin_width); None for digits.
        self.bin_width = bin_width

    def _result(self, probs, idx) -> dict:
        result = {"class": self.classes[idx], "confidence": float(probs[idx])}
        if self.bin_width is not None:
            result["bin_width"] = self.bin_width
        if self.label_config_tag == "digit" and idx == probs.argmax():
            result["digit"] = clear_digit(self.classes, probs)
        return result

    def preprocess(self, image_path):
        img = cv2.imread(str(image_path))
        if img is None:
            raise ValueError(f"Failed to read image: {image_path}")
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        img = cv2.resize(img, (self.resolution, self.resolution))
        img = img.astype(np.float32) / 255.0
        img = (img - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        return img.transpose(2, 0, 1)[np.newaxis, ...]

    def preprocess_bytes(self, image_bytes):
        nparr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Failed to decode image bytes")
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        img = cv2.resize(img, (self.resolution, self.resolution))
        img = img.astype(np.float32) / 255.0
        img = (img - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        return img.transpose(2, 0, 1)[np.newaxis, ...]

    def predict(self, image_path):
        img = self.preprocess(image_path)
        result = self.compiled([img])[self.compiled.output(0)][0]
        # Numerically stable softmax (subtract max to prevent overflow)
        result = result - result.max()
        exp_result = np.exp(result)
        probs = exp_result / exp_result.sum()
        idx = probs.argmax()
        return self._result(probs, idx)

    def predict_from_bytes(self, image_bytes):
        img = self.preprocess_bytes(image_bytes)
        result = self.compiled([img])[self.compiled.output(0)][0]
        result = result - result.max()
        exp_result = np.exp(result)
        probs = exp_result / exp_result.sum()
        idx = probs.argmax()
        return self._result(probs, idx)

    def predict_detailed(self, image_path, top_k=3):
        """Return top-K predictions with softmax probabilities."""
        img = self.preprocess(image_path)
        result = self.compiled([img])[self.compiled.output(0)][0]
        result = result - result.max()
        exp_result = np.exp(result)
        probs = exp_result / exp_result.sum()

        k = min(top_k, len(self.classes))
        top_indices = probs.argsort()[::-1][:k]

        return [self._result(probs, idx) for idx in top_indices]

    def predict_detailed_from_bytes(self, image_bytes, top_k=3):
        """Return top-K predictions from bytes without a disk round-trip."""
        img = self.preprocess_bytes(image_bytes)
        result = self.compiled([img])[self.compiled.output(0)][0]
        result = result - result.max()
        exp_result = np.exp(result)
        probs = exp_result / exp_result.sum()

        k = min(top_k, len(self.classes))
        top_indices = probs.argsort()[::-1][:k]

        return [self._result(probs, idx) for idx in top_indices]


class Regressor:
    """
    Regression-based inference for continuous arrow models.

    Outputs a dial position (0.0-9.9) instead of a class label.
    """

    def __init__(self, model_path, resolution, label_config_tag, device="GPU"):
        core = ov.Core()
        model = core.read_model(model_path)
        self.compiled = core.compile_model(model, device)
        self.resolution = resolution
        self.label_config_tag = label_config_tag
        self.model_path = model_path

    def preprocess(self, image_path):
        """Same preprocessing as Classifier."""
        img = cv2.imread(str(image_path))
        if img is None:
            raise ValueError(f"Failed to read image: {image_path}")
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        img = cv2.resize(img, (self.resolution, self.resolution))
        img = img.astype(np.float32) / 255.0
        img = (img - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        return img.transpose(2, 0, 1)[np.newaxis, ...]

    def preprocess_bytes(self, image_bytes):
        nparr = np.frombuffer(image_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Failed to decode image bytes")
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        img = cv2.resize(img, (self.resolution, self.resolution))
        img = img.astype(np.float32) / 255.0
        img = (img - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        return img.transpose(2, 0, 1)[np.newaxis, ...]

    def _position(self, tensor) -> float:
        """Unrounded dial position, 0 to 10. One run of the model."""
        raw_output = self.compiled([tensor])[self.compiled.output(0)][0]
        return 10.0 / (1.0 + np.exp(-float(raw_output[0])))

    def _predict(self, tensor) -> dict:
        position = self._position(tensor)
        confidence = shift_confidence(position, [self._position(copy) for copy in shifted_copies(tensor)])
        return {"class": self._class_name(position), "confidence": confidence}

    @staticmethod
    def _class_name(position: float) -> str:
        """Same format as the ground truth folders, e.g. "3.7"."""
        return f"{max(0.0, min(9.9, position)):.1f}"

    def predict(self, image_path):
        """
        Run regression inference.

        Returns:
            dict with 'class' (string like "3.7") and 'confidence' (float 0.0-1.0, see dial_confidence.py)
        """
        return self._predict(self.preprocess(image_path))

    def predict_class(self, image_path) -> str:
        """The 'class' of ``predict`` without its confidence, which takes four more runs of the model."""
        return self._class_name(self._position(self.preprocess(image_path)))

    def predict_from_bytes(self, image_bytes):
        return self._predict(self.preprocess_bytes(image_bytes))

    def predict_detailed(self, image_path, top_k=3):
        """
        For regression, return a single prediction (no top-K concept).

        Returns list with one entry for API compatibility with Classifier.predict_detailed().
        """
        return [self.predict(image_path)]

    def predict_detailed_from_bytes(self, image_bytes, top_k=3):
        """For regression, return single prediction from bytes (no top-K concept)."""
        return [self.predict_from_bytes(image_bytes)]


def with_own_infer_request(classifier):
    """Copy of a model for use in another thread; other backends are returned unchanged.

    A CompiledModel keeps one infer request and reuses it for every call, so a second thread fails with
    "Infer Request is busy". The copy uses the same compiled model but has its own request, so a long
    scan neither disturbs a reading nor holds the lock of the inference service.
    """
    if not isinstance(classifier, (Classifier, Regressor)):
        return classifier
    clone = copy.copy(classifier)
    clone.compiled = ov.CompiledModel(classifier.compiled)
    return clone


def _detect_training_mode(model_path: str) -> str:
    """
    Detect whether a model is discrete (classification) or continuous (regression).

    Checks metadata.json in the model directory first, falls back to filename pattern.

    Returns:
        "discrete" or "continuous"
    """
    model_dir = Path(model_path).parent
    metadata_file = model_dir / "metadata.json"

    if metadata_file.exists():
        try:
            with open(metadata_file, "r") as f:
                metadata = json.load(f)
            return metadata.get("training_mode", "discrete")
        except Exception:
            pass

    # Fallback: check filename pattern
    filename = Path(model_path).stem
    if "_continuous_" in filename:
        return "continuous"

    return "discrete"


def _create_arrows_backend(config: dict) -> OpenCVArrowDetector | CalibratedArrowDetector | None:
    """Create the geometric arrow detector for arrows_mode 'opencv' or 'calibrated', else None.

    Returns None when the ML model path should be used instead.
    """
    inference_cfg = config.get("inference", {})
    mode = inference_cfg.get("arrows_mode", "model")

    if mode == "calibrated":
        return CalibratedArrowDetector.from_config(config)
    if mode != "opencv":
        return None

    opencv_cfg = inference_cfg.get("opencv_arrows", {})
    return OpenCVArrowDetector(
        hue_ranges=opencv_cfg.get("hue_ranges"),
        saturation_min=opencv_cfg.get("saturation_min", 50),
        value_min=opencv_cfg.get("value_min", 50),
    )


class InferenceService:
    """Thread-safe inference service with hot-reload support."""

    def __init__(self):
        self.lock = ModelLock()
        self.has_worked = False  # a whole reading was recognized since the start
        self._digits_classifier = None
        self._arrows_classifier = None
        self._reloading = False

    def initialize(self, config: dict):
        """Initialize classifiers from config.

        Tolerates missing model files: if a model file does not exist,
        the corresponding classifier is left as None and a warning is logged.
        """
        with self.lock.models():
            inference_config = config["inference"]

            # --- Digits (always classification) ---
            digits_path = inference_config["digits_model"]
            try:
                if not Path(digits_path).exists():
                    raise FileNotFoundError(f"Model file not found: {digits_path}")
                validate_model_config(
                    digits_path,
                    "digits",
                    inference_config["digits_classes"],
                    inference_config["digits_resolution"],
                )
                self._digits_classifier = Classifier(
                    digits_path,
                    inference_config["digits_classes"],
                    inference_config["digits_resolution"],
                    "digit",
                    device=inference_config.get("device", "GPU"),
                )
            except Exception as e:
                logger.warning(f"Digits model not found at {digits_path} -- inference disabled for digits: {e}")
                self._digits_classifier = None

            # --- Arrows (OpenCV mode or ML model) ---
            opencv_detector = _create_arrows_backend(config)
            if opencv_detector is not None:
                self._arrows_classifier = opencv_detector
                logger.info(f"Arrows initialized in {type(opencv_detector).__name__} mode")
            else:
                arrows_path = inference_config["arrows_model"]
                try:
                    if not Path(arrows_path).exists():
                        raise FileNotFoundError(f"Model file not found: {arrows_path}")
                    arrows_mode = _detect_training_mode(arrows_path)

                    if arrows_mode == "continuous":
                        # Regression model — no class list validation needed
                        self._arrows_classifier = Regressor(
                            arrows_path,
                            inference_config["arrows_resolution"],
                            "arrow_value",
                            device=inference_config.get("device", "GPU"),
                        )
                        logger.info("Arrows model initialized in REGRESSION mode")
                    else:
                        validate_model_config(
                            arrows_path,
                            "arrows",
                            inference_config["arrows_classes"],
                            inference_config["arrows_resolution"],
                        )
                        self._arrows_classifier = Classifier(
                            arrows_path,
                            inference_config["arrows_classes"],
                            inference_config["arrows_resolution"],
                            "arrow_value",
                            device=inference_config.get("device", "GPU"),
                            bin_width=arrow_bin_width(inference_config["arrows_classes"]),
                        )
                        logger.info("Arrows model initialized in CLASSIFICATION mode")
                except Exception as e:
                    logger.warning(f"Arrows model not found at {arrows_path} -- inference disabled for arrows: {e}")
                    self._arrows_classifier = None

            logger.info(f"Inference service initialized (loaded: {self.loaded_model_types})")

    def reload_models(self, config: dict):
        """
        Hot-reload models from updated config.
        Blocks inference during reload.

        Tolerates missing model files: if a model file does not exist,
        the corresponding classifier is set to None and a warning is logged.
        Raises RecognitionHangs if a position in front of it does not end.
        """
        with self.lock.models(WAIT_S, ". The change is saved and is used after a restart"):
            self._reloading = True
            try:
                logger.info("Starting model hot-reload...")

                inference_config = config["inference"]

                # --- Digits (always classification) ---
                new_digits = None
                digits_path = inference_config["digits_model"]
                try:
                    if not Path(digits_path).exists():
                        raise FileNotFoundError(f"Model file not found: {digits_path}")
                    validate_model_config(
                        digits_path,
                        "digits",
                        inference_config["digits_classes"],
                        inference_config["digits_resolution"],
                    )
                    new_digits = Classifier(
                        digits_path,
                        inference_config["digits_classes"],
                        inference_config["digits_resolution"],
                        "digit",
                        device=inference_config.get("device", "GPU"),
                    )
                except Exception as e:
                    logger.warning(f"Digits model not found at {digits_path} -- inference disabled for digits: {e}")

                # --- Arrows (OpenCV mode or ML model) ---
                opencv_detector = _create_arrows_backend(config)
                if opencv_detector is not None:
                    new_arrows = opencv_detector
                    logger.info(f"Arrows reloaded in {type(opencv_detector).__name__} mode")
                else:
                    new_arrows = None
                    arrows_path = inference_config["arrows_model"]
                    try:
                        if not Path(arrows_path).exists():
                            raise FileNotFoundError(f"Model file not found: {arrows_path}")
                        arrows_mode = _detect_training_mode(arrows_path)

                        if arrows_mode == "continuous":
                            new_arrows = Regressor(
                                arrows_path,
                                inference_config["arrows_resolution"],
                                "arrow_value",
                                device=inference_config.get("device", "GPU"),
                            )
                            logger.info("Arrows model reloaded in REGRESSION mode")
                        else:
                            validate_model_config(
                                arrows_path,
                                "arrows",
                                inference_config["arrows_classes"],
                                inference_config["arrows_resolution"],
                            )
                            new_arrows = Classifier(
                                arrows_path,
                                inference_config["arrows_classes"],
                                inference_config["arrows_resolution"],
                                "arrow_value",
                                device=inference_config.get("device", "GPU"),
                                bin_width=arrow_bin_width(inference_config["arrows_classes"]),
                            )
                            logger.info("Arrows model reloaded in CLASSIFICATION mode")
                    except Exception as e:
                        logger.warning(f"Arrows model not found at {arrows_path} -- inference disabled for arrows: {e}")

                # Atomic swap
                self._digits_classifier = new_digits
                self._arrows_classifier = new_arrows

                logger.info(f"Model hot-reload completed (loaded: {self.loaded_model_types})")
                return True

            finally:
                self._reloading = False

    def predict(self, model_type: str, image_path: str) -> dict:
        """
        Run inference. Waits if model is being reloaded.

        Args:
            model_type: "digits" or "arrows"
            image_path: Path to image file

        Returns:
            Prediction dict with 'class' and 'confidence'

        Raises:
            RuntimeError: If the requested model type is not loaded.
        """
        with self.lock.position():
            if model_type == "digits":
                if self._digits_classifier is None:
                    raise RuntimeError("No digits model loaded")
                return self._digits_classifier.predict(image_path)
            elif model_type == "arrows":
                if self._arrows_classifier is None:
                    raise RuntimeError("No arrows model loaded")
                return self._arrows_classifier.predict(image_path)
            else:
                raise ValueError(f"Unknown model type: {model_type}")

    def predict_detailed(self, model_type: str, image_path: str, top_k: int = 3) -> list:
        """Run inference and return top-K predictions.

        Raises:
            RuntimeError: If the requested model type is not loaded.
        """
        with self.lock.position():
            if model_type == "digits":
                if self._digits_classifier is None:
                    raise RuntimeError("No digits model loaded")
                return self._digits_classifier.predict_detailed(image_path, top_k)
            elif model_type == "arrows":
                if self._arrows_classifier is None:
                    raise RuntimeError("No arrows model loaded")
                return self._arrows_classifier.predict_detailed(image_path, top_k)
            else:
                raise ValueError(f"Unknown model type: {model_type}")

    def predict_from_bytes(
        self, model_type: str, image_bytes: bytes, image_id: str | None = None, wait_s: float = HANG_S
    ) -> dict:
        """Run inference from raw image bytes without a disk round-trip.

        ``image_id`` (e.g. "analog_2") selects the per-dial calibration in arrows_mode 'calibrated';
        other backends ignore it. ``wait_s`` is the longest wait behind another position, see ModelLock.
        """
        with self.lock.position(wait_s):
            if model_type == "digits":
                if self._digits_classifier is None:
                    raise RuntimeError("No digits model loaded")
                return self._digits_classifier.predict_from_bytes(image_bytes)
            elif model_type == "arrows":
                if self._arrows_classifier is None:
                    raise RuntimeError("No arrows model loaded")
                if isinstance(self._arrows_classifier, CalibratedArrowDetector):
                    return self._arrows_classifier.predict_from_bytes(image_bytes, image_id=image_id)
                return self._arrows_classifier.predict_from_bytes(image_bytes)
            else:
                raise ValueError(f"Unknown model type: {model_type}")

    def predict_detailed_from_bytes(
        self, model_type: str, image_bytes: bytes, top_k: int = 3, image_id: str | None = None
    ) -> list:
        """Run inference from raw image bytes and return top-K predictions (``image_id``: see predict_from_bytes)."""
        with self.lock.position():
            if model_type == "digits":
                if self._digits_classifier is None:
                    raise RuntimeError("No digits model loaded")
                return self._digits_classifier.predict_detailed_from_bytes(image_bytes, top_k)
            elif model_type == "arrows":
                if self._arrows_classifier is None:
                    raise RuntimeError("No arrows model loaded")
                if isinstance(self._arrows_classifier, CalibratedArrowDetector):
                    return self._arrows_classifier.predict_detailed_from_bytes(image_bytes, top_k, image_id=image_id)
                return self._arrows_classifier.predict_detailed_from_bytes(image_bytes, top_k)
            else:
                raise ValueError(f"Unknown model type: {model_type}")

    def update_arrow_rois(self, rois: dict | None) -> None:
        """Hand the current analog ROIs to a calibrated arrow backend (stale-calibration check); else no-op."""
        with self.lock.models():
            if isinstance(self._arrows_classifier, CalibratedArrowDetector):
                self._arrows_classifier.set_rois(rois)

    def get_classifier(self, model_type: str) -> Classifier:
        """Get classifier (for backward compatibility)."""
        if model_type == "digits":
            return self._digits_classifier
        elif model_type == "arrows":
            return self._arrows_classifier
        else:
            raise ValueError(f"Unknown model type: {model_type}")

    def is_reloading(self) -> bool:
        """Check if models are currently being reloaded."""
        return self._reloading

    @property
    def models_loaded(self) -> bool:
        """Check if both model types are loaded and ready."""
        return self._digits_classifier is not None and self._arrows_classifier is not None

    @property
    def loaded_model_types(self) -> list:
        """Return list of model types that are loaded."""
        types = []
        if self._digits_classifier is not None:
            types.append("digits")
        if self._arrows_classifier is not None:
            types.append("arrows")
        return types

    @property
    def digits_classifier(self) -> Classifier:
        """Get digits classifier."""
        return self._digits_classifier

    @property
    def arrows_classifier(self) -> Classifier:
        """Get arrows classifier."""
        return self._arrows_classifier


def validate_model_config(model_path: str, model_type: str, classes: list, resolution: int) -> None:
    """
    Validate model filename against config values.

    Model filename patterns:
      - arrows: model_arrows_<model>_c<num_classes>_r<resolution>
      - digits: model_digits_<model>_r<resolution>

    If filename conforms to pattern, validates that embedded values match config.
    Raises ValueError if mismatch found.
    """
    filename = Path(model_path).stem

    if model_type == "arrows":
        # Check continuous pattern first (with optional _s{seed} suffix)
        continuous_pattern = r"^model_arrows_(.+)_continuous_r(\d+)(?:_s\d+)?$"
        continuous_match = re.match(continuous_pattern, filename)
        if continuous_match:
            file_resolution = int(continuous_match.group(2))
            if file_resolution != resolution:
                msg = f"arrows resolution mismatch: filename has r{file_resolution}, config has {resolution}"
                logger.error(msg)
                raise ValueError(msg)
            logger.info(f"Arrows continuous model validated: {filename} (resolution={resolution})")
            return

        # Check discrete pattern: model_arrows_<model>_c<num_classes>_r<resolution> (with optional _s{seed} suffix)
        pattern = r"^model_arrows_(.+)_c(\d+)_r(\d+)(?:_s\d+)?$"
        match = re.match(pattern, filename)
        if match:
            file_num_classes = int(match.group(2))
            file_resolution = int(match.group(3))
            config_num_classes = len(classes)

            errors = []
            if file_num_classes != config_num_classes:
                errors.append(
                    f"arrows class count mismatch: filename has c{file_num_classes}, config has {config_num_classes} classes"
                )
            if file_resolution != resolution:
                errors.append(f"arrows resolution mismatch: filename has r{file_resolution}, config has {resolution}")

            if errors:
                for error in errors:
                    logger.error(error)
                raise ValueError("; ".join(errors))

            logger.info(f"Arrows model validated: {filename} (classes={config_num_classes}, resolution={resolution})")

    elif model_type == "digits":
        # Pattern: model_digits_<model>_r<resolution> (with optional _s{seed} suffix)
        pattern = r"^model_digits_(.+)_r(\d+)(?:_s\d+)?$"
        match = re.match(pattern, filename)
        if match:
            file_resolution = int(match.group(2))

            if file_resolution != resolution:
                msg = f"digits resolution mismatch: filename has r{file_resolution}, config has {resolution}"
                logger.error(msg)
                raise ValueError(msg)

            logger.info(f"Digits model validated: {filename} (resolution={resolution})")


_inference_service = None


def get_inference_service() -> InferenceService:
    """Get the global InferenceService instance (lazy singleton)."""
    global _inference_service
    if _inference_service is None:
        _inference_service = InferenceService()
    return _inference_service
