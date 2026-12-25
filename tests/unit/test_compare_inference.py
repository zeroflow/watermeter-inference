"""Limits of scripts/compare_inference.py (OpenVINO comparison) and a small run through the service."""

import copy
import importlib.util
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import openvino
import pytest
import yaml
from openvino import opset13 as ops

ROOT = Path(__file__).resolve().parents[2]


def _load_script():
    spec = importlib.util.spec_from_file_location("compare_inference", ROOT / "scripts" / "compare_inference.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci = _load_script()


def _digit(cls="3", confidence=0.99):
    return {"class": cls, "confidence": confidence, "sha256": "x"}


def _arrow(position, cls=None):
    return {"class": cls or f"{position:.1f}", "confidence": 0.9, "position": position, "sha256": "x"}


def _result():
    """A minimal result: one accepted and one rejected frame, one labelled digit and one labelled arrow."""
    crops = {"digit_1": _digit(), "analog_1": _arrow(4.2)}
    accepted = {"status": "accepted", "accepted": 3.4, "published": 3.4, "crops": crops}
    rejected = {"status": "rejected", "accepted": None, "published": 3.4, "rejected": 9.9, "crops": crops}
    result = {
        "format": ci.FORMAT,
        "inputs": {"code": "c", "files": {"config.yaml": "1", "frames/a.jpg": "2"}},
        "confidence_threshold": 0.8,
        "conditions": {k: "x" for k in ("openvino", "python", "opencv", "device", "recorded_at")},
        "timing": {"alignment": {"median_ms_per_frame": 1.0}},
        "frames": {"model": {"day": {"a": accepted, "b": rejected}}},
        "crops": {
            "digits m": {"model_type": "digits", "items": {"digits/3/a.jpg": _digit()}},
            "arrows m": {"model_type": "arrows", "items": {"arrows/4.2/a.jpg": _arrow(4.2)}},
        },
    }
    return copy.deepcopy(result)  # the frames share their crops above


def _with_digits(old, new):
    a, b = _result(), _result()
    a["crops"]["digits m"]["items"]["digits/3/a.jpg"] = old
    b["crops"]["digits m"]["items"]["digits/3/a.jpg"] = new
    return ci.compare(a, b)


def _with_arrows(old, new):
    a, b = _result(), _result()
    a["crops"]["arrows m"]["items"]["arrows/4.2/a.jpg"] = old
    b["crops"]["arrows m"]["items"]["arrows/4.2/a.jpg"] = new
    return ci.compare(a, b)


def test_equal_results_have_no_difference():
    report = ci.compare(_result(), _result())
    assert report.differences == []
    assert report.compared == {"digits": 3, "arrows": 3, "frames": 2, "accepted totals": 1}


@pytest.mark.parametrize(
    "old,new,different",
    [
        (("3", 0.99), ("3", 0.10), False),  # only the class counts
        (("3", 0.99), ("5", 0.99), True),
        (("3", 0.80), ("5", 0.10), True),  # at the threshold counts as confident, as in the service
        (("3", 0.10), ("5", 0.80), True),  # confident in the new run only
        (("3", 0.79), ("5", 0.79), False),
        (("NAN", 0.99), ("5", 0.99), True),
    ],
)
def test_digit_limit(old, new, different):
    report = _with_digits(_digit(*old), _digit(*new))
    assert bool(report.differences) is different
    assert report.low_confidence_digit_changes == (old[0] != new[0] and not different)


@pytest.mark.parametrize(
    "old,new,different",
    [
        (4.20, 4.25, False),
        (4.20, 4.2501, True),
        (4.25, 4.20, False),
        (9.98, 0.02, False),  # 0.04 across the wrap
        (0.02, 9.98, False),
        (9.97, 0.03, True),
        (9.95, 0.0, False),
        (0.0, 10.0, False),  # an unclamped regressor output is the same place
        (2.0, 7.0, True),
    ],
)
def test_arrow_limit_is_circular(old, new, different):
    assert bool(_with_arrows(_arrow(old), _arrow(new)).differences) is different


def test_rounded_arrow_change_within_the_limit_is_only_counted():
    report = _with_arrows(_arrow(3.7499, "3.7"), _arrow(3.7501, "3.8"))
    assert report.differences == []
    assert report.rounded_arrow_changes == 1


def test_arrow_without_position_uses_the_class():
    old, new = {"class": "3.0", "confidence": 0.5}, {"class": "4.0", "confidence": 0.5}
    assert _with_arrows(old, dict(old)).differences == []
    assert _with_arrows(old, new).differences


def test_arrow_without_reading():
    nan = {"class": "NaN", "confidence": 0.0}
    assert _with_arrows(nan, dict(nan)).differences == []
    assert _with_arrows(nan, _arrow(4.2)).differences
    assert _with_arrows(_arrow(4.2), nan).differences


@pytest.mark.parametrize("both", [True, False])
def test_inference_error_is_a_difference_even_in_both(both):
    error = {"class": "ERROR", "confidence": 0.0, "error": "x"}
    assert _with_digits(error if both else _digit("3", 0.1), error).differences
    assert _with_arrows(error if both else _arrow(4.2), error).differences


@pytest.mark.parametrize(
    "change",
    [
        {"accepted": 3.4001},
        {"published": 3.4001},
        {"status": "rejected", "accepted": None},
        {"status": "alignment_failed", "accepted": None},
    ],
)
def test_any_change_of_an_accepted_total_is_a_difference(change):
    new = _result()
    new["frames"]["model"]["day"]["a"].update(change)
    assert ci.compare(_result(), new).differences


def test_failed_frame_is_a_difference_even_in_both():
    old, new = _result(), _result()
    for result in (old, new):
        result["frames"]["model"]["day"]["b"]["status"] = "error"
    assert len(ci.compare(old, new).differences) == 2


def test_rejected_total_is_only_counted():
    new = _result()
    new["frames"]["model"]["day"]["b"]["rejected"] = 9.8
    report = ci.compare(_result(), new)
    assert (report.differences, report.rejected_total_changes) == ([], 1)


@pytest.mark.parametrize(
    "path",
    [
        ("frames", "model"),
        ("frames", "model", "day"),
        ("frames", "model", "day", "b"),
        ("frames", "model", "day", "a", "crops", "digit_1"),
        ("crops", "arrows m"),
        ("crops", "digits m", "items", "digits/3/a.jpg"),
    ],
)
def test_missing_and_additional_items_are_differences(path):
    shorter = _result()
    parent = shorter
    for key in path[:-1]:
        parent = parent[key]
    del parent[path[-1]]
    assert any("missing in the new" in d for d in ci.compare(_result(), shorter).differences)
    assert any("only in the new" in d for d in ci.compare(shorter, _result()).differences)


def test_comparing_nothing_is_not_a_pass():
    empty = _result()
    empty["frames"], empty["crops"] = {}, {}
    assert ci.compare(empty, copy.deepcopy(empty)).differences


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r["inputs"].update(code="other"),
        lambda r: r["inputs"]["files"].update({"config.yaml": "other"}),
        lambda r: r["inputs"]["files"].pop("frames/a.jpg"),
        lambda r: r["inputs"]["files"].update({"frames/b.jpg": "3"}),
        lambda r: r.update(confidence_threshold=0.5),
        lambda r: r.update(format=0),
    ],
)
def test_other_inputs_are_refused(change):
    other = _result()
    change(other)
    with pytest.raises(ci.NotComparable):
        ci.compare(_result(), other)


def test_exit_codes(tmp_path, capsys):
    changed, foreign = _result(), _result()
    changed["frames"]["model"]["day"]["a"]["accepted"] = 3.5
    foreign["inputs"]["code"] = "other"
    paths = {}
    for name, result in (("old", _result()), ("same", _result()), ("changed", changed), ("foreign", foreign)):
        paths[name] = str(tmp_path / f"{name}.json")
        Path(paths[name]).write_text(json.dumps(result))
    assert ci.main(["compare", paths["old"], paths["same"]]) == 0
    assert ci.main(["compare", paths["old"], paths["changed"]]) == 1
    assert "accepted 3.4 -> 3.5" in capsys.readouterr().out
    assert ci.main(["compare", paths["old"], paths["foreign"]]) == 2


def test_frame_times():
    assert ci.frame_time(Path("a/2026-10-03/191331_996711.jpg")) == datetime(2026, 10, 3, 19, 13, 31, 996711)
    assert ci.frame_time(Path("a/20261007-194509-201033.jpg")) == datetime(2026, 10, 7, 19, 45, 9, 201033)
    with pytest.raises(ValueError):
        ci.frame_time(Path("a/frame.jpg"))


# --- run, with the committed snapshot and the committed bootstrap models ---


def _run(inputs, output, timing_runs=0):
    """In a process of its own: conftest.py replaces OpenVINO and the service singletons in this one."""
    command = [sys.executable, "scripts/compare_inference.py", "run", "--inputs", str(inputs), "--output", str(output)]
    done = subprocess.run(
        command + ["--timing-runs", str(timing_runs)], cwd=ROOT, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(output.read_text())


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    root = tmp_path_factory.mktemp("inputs")
    config = yaml.safe_load((ROOT / "tests/fixtures/oneshot_config.yaml").read_text())
    models = {}
    for kind in ("digits", "arrows"):
        source = next((ROOT / "pretrained" / kind).glob("*.xml"))
        shutil.copytree(source.parent, root / "models" / kind)
        config["inference"][f"{kind}_model"] = f"models/{kind}/{source.name}"
        models[kind] = source.stem
    # The same network as a regressor: only its first output
    regressor = root / "models" / "regressor"
    shutil.copytree(root / "models" / "arrows", regressor)
    (regressor / "metadata.json").unlink()
    network = openvino.Core().read_model(regressor / f"{models['arrows']}.xml")
    first = ops.slice(network.output(0).get_node().input_value(0), [0], [1], [1], [1])
    openvino.save_model(openvino.Model([first], network.get_parameters()), regressor / "first.xml")
    # Settings that must have no effect in a replay
    config["homeassistant"]["enabled"] = True
    config["confirmation"].update(enabled=True, min_warnings=0)
    config["inference"]["data_collection"] = {"enabled": True, "quota_per_class": 10}
    config["low_confidence"].update(save_enabled=True, save_path=str(root / "must-not-exist"))
    config["logging"]["file"] = str(root / "must-not-exist" / "x.log")
    (root / "config.yaml").write_text(yaml.safe_dump(config))
    snapshot = ROOT / "tests/fixtures/meter_snapshot.jpg"
    for name in ("2026-01-01/235900_000000", "2026-01-02/000000_000000", "2026-01-02/000100_000000"):
        target = root / "frames" / f"{name}.jpg"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(snapshot, target)
    for kind in ("digits", "arrows"):
        (root / "crops" / kind / "0").mkdir(parents=True)
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            shutil.copy(snapshot, root / "crops" / kind / "0" / name)
    spec = {
        "sequences": [{"name": "day", "frames": "frames", "start_value": 35.9}],
        "setups": [
            {"name": "classifier"},
            {"name": "regressor", "inference": {"arrows_model": "models/regressor/first.xml"}},
            {"name": "opencv", "inference": {"arrows_mode": "opencv"}},
        ],
        "crop_setups": [
            {"name": "digits", "model_type": "digits"},
            {"name": "arrows", "model_type": "arrows", "every": 2},
        ],
    }
    (root / "spec.json").write_text(json.dumps(spec))
    return root


@pytest.fixture(scope="module")
def recorded(inputs, tmp_path_factory):
    before = sorted(inputs.rglob("*"))
    out = tmp_path_factory.mktemp("results")
    results = [_run(inputs, out / f"{i}.json", timing_runs=1) for i in range(2)]
    assert sorted(inputs.rglob("*")) == before, "a replay writes nothing into its inputs"
    return results


def test_run_is_repeatable(recorded):
    first, second = recorded
    assert ci.compare(first, second).differences == []
    assert set(first["frames"]) == {"classifier", "regressor", "opencv"}
    for sequences in first["frames"].values():
        assert list(sequences["day"]) == [
            "frames/2026-01-01/235900_000000.jpg",
            "frames/2026-01-02/000000_000000.jpg",
            "frames/2026-01-02/000100_000000.jpg",
        ]
        for record in sequences["day"].values():
            assert record["status"] in ("accepted", "waiting", "rejected")
            assert len(record["crops"]) == 7


def test_run_records_unrounded_regressor_positions(recorded):
    crops = recorded[0]["frames"]["regressor"]["day"]["frames/2026-01-01/235900_000000.jpg"]["crops"]
    for crop_id, record in crops.items():
        assert ("position" in record) is crop_id.startswith("analog_")
        if "position" in record:
            assert float(record["class"]) == pytest.approx(min(9.9, record["position"]), abs=0.0501)


def test_run_reads_every_nth_crop(recorded):
    crops = recorded[0]["crops"]
    assert list(crops["digits"]["items"]) == ["digits/0/a.jpg", "digits/0/b.jpg", "digits/0/c.jpg"]
    assert list(crops["arrows"]["items"]) == ["arrows/0/a.jpg", "arrows/0/c.jpg"]


def test_run_records_inputs_and_conditions(recorded, inputs):
    result = recorded[0]
    files = result["inputs"]["files"]
    assert files["config.yaml"] == ci.file_hash(inputs / "config.yaml")
    assert any(f.endswith(".bin") for f in files) and any(f.startswith("frames/") for f in files)
    assert result["conditions"]["devices"]["classifier"]["digits_execution_devices"] == "['CPU']"
    assert result["timing"]["crops digits"]["median_ms_per_crop"] > 0


def test_start_value_and_clock_reach_the_service(inputs, tmp_path):
    """Accepted readings depend on the start value; above the snapshot they are rejected as reverse flow."""
    root = tmp_path / "inputs"
    shutil.copytree(inputs, root)
    spec = json.loads((root / "spec.json").read_text())
    spec["setups"], spec["crop_setups"] = [spec["setups"][2]], []

    def replay(start_value):
        spec["sequences"][0]["start_value"] = start_value
        (root / "spec.json").write_text(json.dumps(spec))
        return list(_run(root, tmp_path / f"{start_value}.json")["frames"]["opencv"]["day"].values())

    assert {r["status"] for r in replay(5000.0)} == {"rejected"}
    near = {r["accepted"] for r in replay(35.92)}
    assert len(near) == 1 and 35.92 < near.pop() < 36.05


def test_monotonic_clock_follows_the_frames(tmp_path):
    """The age of the last value comes from it. On the real one, hours between two frames would be milliseconds."""
    from watermeter import elapsed, image_watch

    with ci.replay_environment(tmp_path):
        ci.FrameClock.current = datetime(2026, 1, 1, 23, 59)
        start = elapsed.time.monotonic()
        ci.FrameClock.current = datetime(2026, 1, 2, 0, 1)
        assert elapsed.seconds_since(start) == 120
        assert image_watch.time.monotonic() == start + 120
    assert elapsed.time is image_watch.time is time


def test_every_frame_reaches_the_service_as_its_own_image(inputs, tmp_path):
    """Else no two readings agree, and a wrong start value is never corrected."""
    root = tmp_path / "inputs"
    shutil.copytree(inputs, root)
    snapshot = (ROOT / "tests/fixtures/meter_snapshot.jpg").read_bytes()
    for i in range(6):  # bytes after the end of a JPEG do not change the picture
        (root / "frames" / "2026-01-02" / f"0100{i:02}_000000.jpg").write_bytes(snapshot + bytes([i]))
    spec = json.loads((root / "spec.json").read_text())
    spec["setups"], spec["crop_setups"] = [spec["setups"][2]], []
    spec["sequences"][0]["start_value"] = 36.0
    (root / "spec.json").write_text(json.dumps(spec))
    records = list(_run(root, tmp_path / "out.json")["frames"]["opencv"]["day"].values())
    assert [r["status"] for r in records] == ["rejected"] * 7 + ["accepted"] * 2  # the first three are one image


def test_failed_inference_fails_the_run(inputs, tmp_path):
    """A baseline with errors would be useless, so it must not look like a success."""
    root = tmp_path / "inputs"
    shutil.copytree(inputs, root)
    (root / "crops" / "digits" / "0" / "a.jpg").write_bytes(b"not an image")
    with pytest.raises(AssertionError, match="1 of .* failed"):
        _run(root, tmp_path / "broken.json")


def test_service_is_restored_after_a_run(tmp_path):
    from watermeter import calibrated_arrows, watermeter_service

    with ci.replay_environment(tmp_path):
        assert watermeter_service.datetime is ci.FrameClock
        assert calibrated_arrows.CALIBRATION_DIR == tmp_path
    assert watermeter_service.datetime is datetime
    assert calibrated_arrows.CALIBRATION_DIR == Path("/data")
    assert watermeter_service.CalibrationSession.__name__ == "CalibrationSession"
