"""Runs the node check of the connection line in the MQTT step (skipped when node is not installed)."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_connection_line():
    command = ["node", "tests/unit/js/mqtt_connection_check.js"]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "mqtt connection: all checks passed" in result.stdout
