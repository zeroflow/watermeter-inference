"""What kind of model a file is. Its outputs decide, not its ``metadata.json``, which can be damaged, missing or wrong.

A dial model with one output is a regressor, everything else is a classifier. A classifier needs one class per output;
a wrong list would give wrong readings with full confidence, so a model without a matching list is refused.
"""

import logging
from pathlib import Path

import openvino as ov

from .json_files import cause, read_json

logger = logging.getLogger(__name__)

METADATA = "metadata.json"
DIGITS = [str(i) for i in range(10)]


class ModelRefused(ValueError):
    """The model cannot be used. The text is for the owner and has no path."""


def count_outputs(model_path: str) -> int:
    size = ov.Core().read_model(model_path).output(0).partial_shape[-1]
    if size.is_dynamic:
        raise ModelRefused("it does not say how many classes it has")
    return int(size.get_length())


def _listed_classes(model_path: str) -> tuple[list[str] | None, bool]:
    """The classes in the metadata, None if there are none, and whether the file is damaged."""
    path = Path(model_path).with_name(METADATA)
    try:
        classes = read_json(path).get("classes")
    except FileNotFoundError:
        return None, False
    except (OSError, ValueError) as e:
        logger.warning(f"{METADATA} of the model {path.parent.name} cannot be read: {cause(e)}")
        return None, True
    return ([str(c) for c in classes] if isinstance(classes, list) else None), False


def _same(first: list[str], second: list[str]) -> bool:
    try:
        return first == second or [float(c) for c in first] == [float(c) for c in second]  # "3" and "3.0" are one dial
    except ValueError:
        return False


def model_classes(model_type: str, model_path: str, configured: list) -> list[str] | None:
    """The classes in the order of the outputs, None for a regressor. Raises ModelRefused.

    ``configured`` is the list in the config, which was taken from the metadata when the model was activated.
    """
    outputs = count_outputs(model_path)
    if model_type == "arrows" and outputs == 1:
        return None
    listed, damaged = _listed_classes(model_path)
    classes = [str(c) for c in configured or []]
    # The start model for digits, and older ones, do not know NAN; the config lists it all the same
    if model_type == "digits" and outputs == len(DIGITS) and classes == [*DIGITS, "NAN"] and not damaged:
        classes = DIGITS
    setting = f"inference.{model_type}_classes"
    if len(classes) != outputs:
        state = f", and its {METADATA} is damaged" if damaged else ""
        raise ModelRefused(f"it has {outputs} outputs, but {setting} lists {len(classes)} classes{state}")
    if listed and len(listed) == outputs and not _same(listed, classes):
        raise ModelRefused(f"its {METADATA} lists other classes, or another order, than {setting}")
    return classes
