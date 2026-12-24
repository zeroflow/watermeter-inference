"""Runs the node check of the model list on the training page (skipped when node is not installed)."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("model_type", ["digits", "arrows"])
def test_model_list_shows_the_bootstrap_models(model_type):
    """The shipped models have no timm name in their metadata; the list still loads."""
    result = subprocess.run(
        [
            "node",
            "tests/unit/js/model_list_check.js",
            "watermeter/static/training.js",
            f"pretrained/{model_type}/metadata.json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "model list: all checks passed" in result.stdout
