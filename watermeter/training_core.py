"""
Shared training utilities used by both training_manager.py and standalone scripts.

Extracts common training/benchmark logic to avoid duplication:
- Seed management for reproducibility
- Image transforms (train/val)
- Stratified dataset splitting
- Class weight computation
- ONNX and OpenVINO model export
- Image preprocessing for inference/benchmarking
"""

import logging
import os
import random
from pathlib import Path
from typing import List, Tuple

import numpy as np
import torch
from torchvision import transforms
from torchvision.datasets import ImageFolder
from torchvision.datasets.folder import IMG_EXTENSIONS

logger = logging.getLogger(__name__)


# --- Reproducibility ---


def set_all_seeds(seed: int = 42):
    """Set all random seeds for reproducibility."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def worker_init_fn(worker_id: int):
    """Initialize DataLoader worker with unique but reproducible seed."""
    worker_seed = torch.initial_seed() % 2**32
    np.random.seed(worker_seed)
    random.seed(worker_seed)


# --- Best epoch ---


def copy_weights(model: torch.nn.Module) -> dict[str, torch.Tensor]:
    """Copy all weights to the CPU. state_dict() only refers to the tensors that the training goes on changing."""
    return {name: tensor.detach().to("cpu", copy=True) for name, tensor in model.state_dict().items()}


# --- Data transforms ---

# ImageNet normalization constants
IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]


def create_transforms(resolution: int) -> Tuple[transforms.Compose, transforms.Compose]:
    """Create train and validation transforms.

    Train transforms include geometric and color augmentation for domain
    robustness. Val transforms are deterministic (resize + normalize only).
    """
    train_transform = transforms.Compose(
        [
            transforms.Resize((resolution, resolution)),
            transforms.RandomAffine(
                degrees=5, translate=(0.05, 0.1), scale=(0.9, 1.1)
            ),
            transforms.RandomPerspective(distortion_scale=0.1, p=0.3),
            transforms.ColorJitter(
                brightness=0.4, contrast=0.4, saturation=0.3, hue=0.05
            ),
            transforms.GaussianBlur(kernel_size=3, sigma=(0.1, 1.0)),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )

    val_transform = transforms.Compose(
        [
            transforms.Resize((resolution, resolution)),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )

    return train_transform, val_transform


# --- Dataset splitting ---


class LabelledImages(ImageFolder):
    """ImageFolder that leaves out class folders without images, which ImageFolder refuses.

    Moving or deleting the last image of a class leaves its folder behind. The classes that have images are
    numbered without gaps, as if the folder did not exist; ``skipped`` names the others.
    """

    def find_classes(self, directory):
        classes, _ = super().find_classes(directory)
        filled = [name for name in classes if self._has_images(os.path.join(directory, name))]
        self.skipped = [name for name in classes if name not in filled]
        if not filled:
            raise ValueError("No training images found. Label images first.")
        return filled, {name: index for index, name in enumerate(filled)}

    @staticmethod
    def _has_images(folder) -> bool:
        return any(
            name.lower().endswith(IMG_EXTENSIONS)
            for _, _, names in os.walk(folder, followlinks=True)
            for name in names
        )


def stratified_split(dataset, train_ratio: float = 0.8) -> Tuple[List[int], List[int]]:
    """Create stratified train/val split indices.

    Args:
        dataset: A torchvision ImageFolder dataset.
        train_ratio: Fraction of data for training (default 0.8).

    Returns:
        (train_indices, val_indices)
    """
    indices_by_class = {}
    for idx, (_, label) in enumerate(dataset):
        if label not in indices_by_class:
            indices_by_class[label] = []
        indices_by_class[label].append(idx)

    train_idx = []
    val_idx = []
    for label, indices in indices_by_class.items():
        random.shuffle(indices)
        split_point = int(train_ratio * len(indices))
        train_idx.extend(indices[:split_point])
        val_idx.extend(indices[split_point:])

    return train_idx, val_idx


def compute_class_weights(dataset, train_indices: List[int], device: torch.device) -> torch.Tensor:
    """Compute balanced class weights for the training set.

    Returns:
        FloatTensor of class weights on the specified device.
    """
    from sklearn.utils.class_weight import compute_class_weight as sklearn_compute_class_weight

    num_classes = len(dataset.classes)
    train_labels = [dataset.targets[idx] for idx in train_indices]
    unique_labels = np.unique(train_labels)
    computed_weights = sklearn_compute_class_weight("balanced", classes=unique_labels, y=train_labels)
    class_weights = np.ones(num_classes, dtype=np.float32)
    for label, weight in zip(unique_labels, computed_weights):
        class_weights[label] = weight
    return torch.FloatTensor(class_weights).to(device)


# --- Model export ---


def export_to_openvino(model: torch.nn.Module, resolution: int, output_dir: Path, filename: str) -> Tuple[Path, Path]:
    """Export a PyTorch model to ONNX and OpenVINO IR format.

    Uses two independent export strategies:
    1. OpenVINO: Direct PyTorch -> OpenVINO IR via ov.convert_model()
       (bypasses ONNX, works for all models including ConvNeXtV2/EdgeNeXt)
    2. ONNX: Legacy TorchScript export with dynamo=False for portability
       (avoids SequenceEmpty/ConcatFromSequence ops from Dynamo exporter)

    Args:
        model: Trained PyTorch model (must be on CPU and in eval mode).
        resolution: Input image resolution.
        output_dir: Directory to save the exported model files.
        filename: Base filename (without extension).

    Returns:
        (onnx_path, openvino_xml_path)
    """
    import openvino as ov

    output_dir.mkdir(parents=True, exist_ok=True)

    dummy_input = torch.randn(1, 3, resolution, resolution)

    # --- OpenVINO: direct conversion from PyTorch (no ONNX intermediate) ---
    ov_model = ov.convert_model(model, example_input=dummy_input)
    ov_path = output_dir / f"{filename}.xml"
    ov.save_model(ov_model, str(ov_path))

    # --- ONNX: legacy TorchScript exporter (dynamo=False) for portability ---
    onnx_path = output_dir / f"{filename}.onnx"
    torch.onnx.export(
        model,
        dummy_input,
        onnx_path,
        export_params=True,
        opset_version=18,
        dynamo=False,
        input_names=["input"],
        output_names=["output"],
    )

    return onnx_path, ov_path


# --- Inference preprocessing ---


def preprocess_image(image_path: str, resolution: int) -> np.ndarray:
    """Preprocess an image for OpenVINO inference.

    Returns:
        Preprocessed image array with shape (1, 3, H, W).
    """
    import cv2

    img = cv2.imread(str(image_path))
    if img is None:
        raise ValueError(f"Failed to load image: {image_path}")
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    img = cv2.resize(img, (resolution, resolution))
    img = img.astype(np.float32) / 255.0
    img = (img - IMAGENET_MEAN) / IMAGENET_STD
    return img.transpose(2, 0, 1)[np.newaxis, ...].astype(np.float32)


class RegressionArrowDataset(torch.utils.data.Dataset):
    """
    Dataset for arrow regression: maps folder name (e.g. "2.5") to normalized float target.

    Args:
        root_dir: Path to ground_truth directory containing class folders (0.0, 0.1, ..., 9.9)
        transform: torchvision transform to apply to images
    """

    def __init__(self, root_dir: Path, transform=None):
        self.transform = transform
        self.samples = []  # List of (image_path, target_float)

        for class_dir in sorted(root_dir.iterdir()):
            if not class_dir.is_dir():
                continue
            try:
                value = float(class_dir.name)
            except ValueError:
                continue

            target = value / 10.0  # Normalize to [0.0, 1.0)

            for img_path in sorted(class_dir.glob("*.jpg")):
                self.samples.append((str(img_path), target))

        if not self.samples:
            raise ValueError(f"No images found in {root_dir}")

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        img_path, target = self.samples[idx]
        from PIL import Image

        img = Image.open(img_path).convert("RGB")
        if self.transform:
            img = self.transform(img)
        return img, torch.tensor(target, dtype=torch.float32)


def stratified_split_regression(dataset, train_ratio: float = 0.8):
    """
    Stratified train/val split for RegressionArrowDataset.

    Groups samples by their target value (which corresponds to the folder)
    and splits each group proportionally.

    Args:
        dataset: RegressionArrowDataset instance
        train_ratio: Fraction for training

    Returns:
        (train_indices, val_indices)
    """
    from collections import defaultdict

    indices_by_target = defaultdict(list)
    for idx, (_, target) in enumerate(dataset.samples):
        # Use string key to avoid float hashing issues
        key = f"{target:.4f}"
        indices_by_target[key].append(idx)

    train_idx = []
    val_idx = []
    for key, indices in indices_by_target.items():
        random.shuffle(indices)
        split_point = max(1, int(train_ratio * len(indices)))
        train_idx.extend(indices[:split_point])
        val_idx.extend(indices[split_point:])

    return train_idx, val_idx


def regression_predict(raw_output: np.ndarray) -> Tuple[float, float]:
    """
    Apply sigmoid and scale for regression model output.

    Args:
        raw_output: Raw model output (1D array with single element).

    Returns:
        (dial_position, confidence) where dial_position is 0.0-9.9
    """
    sigmoid_val = 1.0 / (1.0 + np.exp(-float(raw_output[0])))
    dial_position = max(0.0, min(9.9, sigmoid_val * 10.0))
    confidence = abs(sigmoid_val - 0.5) * 2.0
    return dial_position, confidence


def circular_error(pred: float, true: float, period: float = 10.0) -> float:
    """Compute shortest-path error on a circular scale.

    For dial values that wrap around (e.g., 9.9 → 0.0), this returns the
    shorter of the two possible distances around the circle.

    Args:
        pred: Predicted value.
        true: True/expected value.
        period: Full period of the circular scale (default 10.0 for dial 0.0-9.9).

    Returns:
        Shortest circular distance between pred and true.
    """
    diff = abs(pred - true)
    return min(diff, period - diff)


def softmax_predict(logits: np.ndarray, classes: List[str]) -> Tuple[str, float]:
    """Apply softmax to logits and return (predicted_class, confidence).

    Args:
        logits: Raw model output array (1D).
        classes: List of class label strings.

    Returns:
        (predicted_class_label, confidence_probability)
    """
    logits = logits - logits.max()  # numerical stability
    probs = np.exp(logits) / np.exp(logits).sum()
    idx = probs.argmax()
    return classes[idx], float(probs[idx])
