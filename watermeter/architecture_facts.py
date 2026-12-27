"""Collects what the Training page says about the architectures of timm. Runs once, when the image is built.

Usage: python architecture_facts.py <target file>

Loads no weights and needs no network: the models are created without memory for their values ("meta" device).
Uses nothing else of this package, so that the Dockerfile can run it before the rest is copied.
"""

import json
import logging
import os
import sys
import warnings
from multiprocessing import get_context
from pathlib import Path

RESOLUTIONS = (128, 160, 192, 224)  # the choices of the training form
MAX_PROCESSES = 4  # about 310 MB each


def facts_of(name: str) -> dict:
    """Parameters without the layer for the ImageNet classes, the resolutions that work, the licence of the weights."""
    import timm
    import torch
    from timm.models import get_pretrained_cfg

    torch.set_num_threads(1)
    resolutions = []
    with torch.device("meta"), torch.no_grad():
        model = timm.create_model(name, pretrained=False, num_classes=1).eval()
        for resolution in RESOLUTIONS:
            try:
                output = model(torch.zeros(2, 3, resolution, resolution))
            except Exception:  # each architecture refuses a wrong size in its own way
                continue
            if getattr(output, "shape", None) == (2, 1):  # a few are only encoders and give no result per class
                resolutions.append(resolution)
    return {
        "name": name,
        "parameters": sum(parameter.numel() for parameter in model.parameters()),
        "resolutions": resolutions,
        "licence": get_pretrained_cfg(name).license,
    }


def usable_names() -> list[str]:
    """Architectures with pretrained weights, without the tiny ones that timm has for its own tests."""
    import timm

    return [name for name in timm.list_models() if timm.is_model_pretrained(name) and not name.startswith("test_")]


def _quiet() -> None:
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)


def main(target: Path) -> None:
    processes = min(MAX_PROCESSES, len(os.sched_getaffinity(0)))
    with get_context("spawn").Pool(processes, initializer=_quiet) as pool:
        facts = pool.map(facts_of, usable_names(), chunksize=8)
    usable = [entry for entry in facts if entry["resolutions"]]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(usable))
    sys.stdout.write(f"{len(usable)} of {len(facts)} architectures can be used\n")


if __name__ == "__main__":
    _quiet()
    main(Path(sys.argv[1]))
