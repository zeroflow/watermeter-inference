"""Runs the node check of the ROI page script (skipped when node is not installed)."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_overlapping_image_loads_keep_the_saved_view():
    """No canvas error and no jump back to step 1, whichever image load ends first. Also which step is open when."""
    result = subprocess.run(
        ["node", "tests/unit/js/roi_image_race_check.js", "watermeter/static/roi-config.js"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "roi image loads: all checks passed" in result.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_find_regions():
    """The step "Find regions": what is shown, named, drawn and saved, and what is not."""
    result = subprocess.run(
        ["node", "tests/unit/js/find_regions_check.js"], cwd=ROOT, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "find regions: all checks passed" in result.stdout
