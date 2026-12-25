"""scripts/replay_archive.py: reading the archive once, and the counts of a replay. All values are invented."""

import json
import math
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
VALUE = 912.3456


def _script(*args):
    """In a process of its own: conftest.py replaces OpenVINO and the service singletons in this one."""
    command = [sys.executable, "scripts/replay_archive.py", *map(str, args)]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout, done.stderr


def _frame(minute, value=VALUE, reference=VALUE):
    digits = {
        f"digit_{i + 1}": {"id": f"digit_{i + 1}", "model": "digits", "class": d, "digit": d, "confidence": 0.99}
        for i, d in enumerate(str(int(value)).zfill(3))
    }
    dials = {
        f"analog_{i + 1}": {
            "id": f"analog_{i + 1}",
            "model": "arrows",
            "class": f"{math.floor(round(value * 10 ** (i + 1), 6) % 10 * 100) / 100:.2f}",
            "confidence": 0.99,
        }
        for i in range(4)
    }
    time = (datetime(2026, 1, 5, 23, 55) + timedelta(minutes=minute)).isoformat()
    return {
        "image": str(minute),
        "time": time,
        "error": None,
        "digits": digits,
        "opencv": dials,
        "reference": reference,
    }


def _recognised(tmp_path, frames):
    roi = {"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1}
    config = {"detection": {"digits": {"count": 3, "rois": [roi] * 3}, "analogs": {"count": 4, "rois": [roi] * 4}}}
    path = tmp_path / "recognised.json"
    path.write_text(json.dumps({"config": config, "modes": ["opencv"], "frames": frames}))
    return path


def test_replay_counts_and_prints_no_reading(tmp_path):
    frames = [_frame(i) for i in range(12)]
    frames[4] = _frame(4, VALUE + 0.1)  # first dial read too far: waits
    frames[6] = _frame(6, VALUE - 0.05)  # refused
    frames[8] = {"time": frames[8]["time"], "error": "low_confidence", "reference": VALUE}
    code, out, err = _script("replay", _recognised(tmp_path, frames), "--every", 1, 5)
    assert code == 0, err
    every, fifth = out.split("opencv, 1 of 5 frame(s): ")
    assert "accepted 9, not aligned 1, rejected 1, waiting 1 (below_previous 1, step_waits 1)" in every
    assert "longest row without an accepted one 1" in every
    assert "published value wrong in 0 of 11 frames" in every
    assert fifth.startswith("accepted 3;")
    assert "912" not in out + err


def test_replay_tells_accepted_and_published_value_apart(tmp_path):
    """The reference is 0.1 lower than the start value: the accepted value follows, the published one is held."""
    frames = [_frame(0)] + [_frame(i, VALUE - 0.1, VALUE - 0.1) for i in range(1, 11)]
    code, out, err = _script("replay", _recognised(tmp_path, frames))
    assert code == 0, err
    assert "accepted 6, of these moved the baseline 1, rejected 5" in out
    assert "accepted value wrong in 5 of 11 frames, at most +0.100" in out
    assert "published value wrong in 10 of 11 frames, at most +0.100" in out


def test_replay_runs_on_the_time_of_the_frames(tmp_path):
    """0.02 m³ per minute is below the hourly limit, so nothing waits."""
    frames = [_frame(i, VALUE + 0.02 * i, VALUE + 0.02 * i) for i in range(6)]
    code, out, err = _script("replay", _recognised(tmp_path, frames))
    assert code == 0, err
    assert "accepted 6;" in out


def test_replay_knows_a_repeated_image(tmp_path):
    frames = [_frame(0)] + [{**_frame(i, VALUE + 0.1), "image": "same"} for i in range(1, 6)]
    code, out, err = _script("replay", _recognised(tmp_path, frames))
    assert code == 0, err
    assert "accepted 1, waiting 5" in out


def test_replay_of_a_mode_that_was_not_recognised(tmp_path):
    code, out, _ = _script("replay", _recognised(tmp_path, [_frame(0)]), "--modes", "model")
    assert code == 2 and "Not recognised: model" in out


@pytest.fixture
def archive(tmp_path):
    config = yaml.safe_load((ROOT / "tests/fixtures/oneshot_config.yaml").read_text())
    for kind in ("digits", "arrows"):
        source = next((ROOT / "pretrained" / kind).glob("*.xml"))
        config["inference"][f"{kind}_model"] = f"/app/models/{kind}/{source.name}"
    config["mqtt"]["password"] = "not-for-the-result"
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(config))
    for name in ("2026-01-01/235900_000000", "2026-01-02/000000_000000", "2026-01-02/000100_000000"):
        target = tmp_path / "raw_archive" / f"{name}.jpg"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "tests/fixtures/meter_snapshot.jpg", target)
    return tmp_path


def test_recognise_then_replay(archive):
    out = archive / "recognised.json"
    paths = ("--archive", archive / "raw_archive", "--config", archive / "config.yaml", "--data-dir", archive)
    paths += ("--models-dir", ROOT / "pretrained", "--output", out)
    code, text, err = _script("recognise", *paths, "--modes", "model", "opencv", "--jobs", 2)
    assert code == 0, err
    assert text == "3 frames, 3 aligned\n"
    data = json.loads(out.read_text())
    assert [f["time"] for f in data["frames"]] == ["2026-01-01T23:59:00", "2026-01-02T00:00:00", "2026-01-02T00:01:00"]
    assert all(len(f["digits"]) == 3 and len(f["model"]) == len(f["opencv"]) == 4 for f in data["frames"])
    assert "not-for-the-result" not in out.read_text()
    code, text, err = _script("replay", out)
    assert code == 0, err
    assert "model, 1 of 1 frame(s): " in text and "opencv, 1 of 1 frame(s): accepted 3;" in text
