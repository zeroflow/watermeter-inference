#!/usr/bin/env python3
"""Record the readings of a fixed set of images, and compare two such records (e.g. before/after an OpenVINO update).

    python scripts/compare_inference.py run --inputs DIR --output result.json
    python scripts/compare_inference.py compare old.json new.json

``run`` replays archived frames through ``WatermeterService.process_reading`` and labelled crops through the
inference backends, so it covers what users get. It needs no network: the image fetch is replaced, and MQTT, data
collection and low-confidence saving are switched off whatever the config says. Never point it at a live /data.

``run`` exits with 1 if a prediction or frame failed with an error.

``compare`` exits with 0 (within the limits), 1 (difference found) or 2 (not comparable: other images, models, config
or code). Limits, see openspec/changes/upgrade-openvino/design.md D2:

- Digits: same class if either run is at or above the confidence threshold.
- Arrows: at most 0.05 apart on the unrounded position. Positions are circular: 9.98 and 0.02 are 0.04 apart. The
  rounded value can still flip between two steps, which matters only if it changes a total.
- Frames: same status, same accepted total and same published total, exactly.
- An item that only one run has, or that failed with an error in either run, is a difference.

Input directory (``config.yaml`` and ``spec.json`` are required, everything else as referenced):

    config.yaml               service config; model paths are relative to the input directory
    reference_raw.jpg, marker_1.jpg, marker_2.jpg, arrow_calibration.json      as in /data
    <sequence>/**/<date>/HHMMSS_ffffff.jpg  or  <sequence>/YYYYMMDD-HHMMSS-ffffff.jpg
    crops/{digits,arrows}/<label>/*.{jpg,png,bmp}
    spec.json                 {"sequences": [{"name", "frames": DIR, "start_value"}],
                               "setups": [{"name", "inference": {overrides}}],
                               "crop_setups": [{"name", "model_type": "digits"|"arrows", "inference": {overrides},
                                                "every": N}]}    (optional: only every Nth crop)

Every setup reads every sequence in time order. The service starts with ``start_value``, accepted one minute before
the first frame, and its clock follows the frame times.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import copy
import dataclasses
import hashlib
import json
import logging
import math
import os
import platform
import re
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import openvino as ov
import yaml

if "watermeter" not in sys.modules:
    # Checkout: scripts/../watermeter. In the image the working directory /app holds the package.
    for _root in (Path.cwd(), Path(__file__).resolve().parent.parent):
        if (_root / "watermeter" / "watermeter_service.py").is_file():
            sys.path.insert(0, str(_root))
            break

from watermeter import calibrated_arrows, inference, watermeter_service  # noqa: E402
from watermeter.image_pipeline import ImagePipeline  # noqa: E402

FORMAT = 1
ARROW_LIMIT = 0.05
EPSILON = 1e-9  # float noise of the subtraction, not a tolerance
MAX_EXAMPLES = 10
FRAME_STATUSES = ("accepted", "waiting", "rejected", "alignment_failed")  # everything else is an error
TIMING_CROPS = 50
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp"}
_ARCHIVE_NAME = re.compile(r"^(\d{6})_(\d{6})$")
_COLLECTION_NAME = re.compile(r"^(\d{8})-(\d{6})-(\d{6})$")


# --- inputs -------------------------------------------------------------------------------------------------------


def frame_time(path: Path) -> datetime:
    """Capture time from the names that the raw archive and the calibration collection use."""
    match = _COLLECTION_NAME.match(path.stem)
    if match:
        return datetime.strptime("".join(match.groups()), "%Y%m%d%H%M%S%f")
    match = _ARCHIVE_NAME.match(path.stem)
    if match:
        return datetime.strptime(path.parent.name + "".join(match.groups()), "%Y-%m-%d%H%M%S%f")
    raise ValueError(f"No capture time in the name of {path}")


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_hash() -> str:
    """Hash of this script and the Python code of the service that is actually imported."""
    digest = hashlib.sha256(Path(__file__).read_bytes())
    package = Path(watermeter_service.__file__).resolve().parent
    for path in sorted(package.rglob("*.py")):
        digest.update(path.relative_to(package).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def isolated_config(config: dict, state_dir: Path) -> dict:
    """Copy of the config without anything that reaches other systems or depends on earlier runs."""
    config = copy.deepcopy(config)
    config.setdefault("images", {}).update(src="http://camera.invalid/", process_separate=False)
    config["mqtt"] = {}
    config.setdefault("homeassistant", {})["enabled"] = False
    config["inference"]["data_collection"] = {"enabled": False}
    config.setdefault("low_confidence", {})["save_enabled"] = False
    config["confirmation"] = {"enabled": False}  # would hold readings until somebody answers
    config["persistence"] = {"enabled": True, "state_file": str(state_dir / "state.json")}
    config.setdefault("alignment", {})["archive_raw_images"] = False
    config["logging"] = {"level": "CRITICAL", "file": None}
    return config


def setup_config(config: dict, inputs: Path, overrides: dict) -> dict:
    """Config of one setup, with model and calibration paths inside the input directory."""
    config = copy.deepcopy(config)
    section = config["inference"]
    section.update(overrides)
    for key in ("digits_model", "arrows_model"):
        section[key] = str(inputs / section[key])
        if not Path(section[key]).is_file():
            raise FileNotFoundError(f"{key}: {section[key]}")
    section["calibrated_arrows"] = {
        **(section.get("calibrated_arrows") or {}),
        "calibration_file": str(inputs / "arrow_calibration.json"),
    }
    if section.get("arrows_mode") == "calibrated" and not (inputs / "arrow_calibration.json").is_file():
        raise FileNotFoundError("arrows_mode calibrated needs arrow_calibration.json")
    return config


# --- replay through the service -------------------------------------------------------------------------------------


class FrameClock(datetime):
    """``datetime`` whose ``now`` is the capture time of the current frame."""

    current = datetime(2000, 1, 1)

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current


class _FrameTime:
    """The module ``time`` for the service, whose ``monotonic`` follows the frames too: ages are measured with it."""

    @staticmethod
    def monotonic() -> float:
        return (FrameClock.current - datetime(2000, 1, 1)).total_seconds()

    def __getattr__(self, name):
        return getattr(time, name)


class _NoCalibration:
    """Stands in for CalibrationSession, which would read and write /data."""

    def __init__(self, *_args, **_kwargs):
        pass

    def on_frame(self, *_args):
        pass


class _Recorder:
    """A compiled model that remembers its first raw output since ``first`` was cleared.

    The runs after the first one are the shifted copies for the confidence.
    """

    def __init__(self, compiled):
        self._compiled = compiled
        self.first = None

    def __call__(self, inputs):
        result = self._compiled(inputs)
        if self.first is None:
            self.first = float(np.asarray(result[self._compiled.output(0)]).ravel()[0])
        return result

    def output(self, index):
        return self._compiled.output(index)


@contextlib.contextmanager
def replay_environment(inputs: Path):
    """Point the service at the input directory and the frame clock, with its own inference service."""
    saved = []

    def patch(target, name, value):
        saved.append((target, name, getattr(target, name)))
        setattr(target, name, value)

    try:
        patch(calibrated_arrows, "CALIBRATION_DIR", inputs)
        patch(ImagePipeline, "REFERENCE_PATH", inputs / "reference_raw.jpg")
        patch(watermeter_service, "CalibrationSession", _NoCalibration)
        patch(inference, "_inference_service", inference.InferenceService())
        for name, module in list(sys.modules.items()):
            if name.startswith("watermeter.") and getattr(module, "datetime", None) is datetime:
                patch(module, "datetime", FrameClock)
            if name.startswith("watermeter.") and getattr(module, "time", None) is time:
                patch(module, "time", _FrameTime())
        yield
    finally:
        for target, name, value in reversed(saved):
            setattr(target, name, value)


def load_backends(config: dict) -> dict[str, float]:
    """Load the models of ``config``. The returned dict is filled with unrounded regressor positions per crop."""
    service = inference.get_inference_service()
    service.initialize(config)
    if not service.models_loaded:
        missing = [kind for kind in ("digits", "arrows") if service.get_classifier(kind) is None]
        raise RuntimeError(f"Models not loaded: {missing}")
    positions: dict[str, float] = {}
    backend = service.arrows_classifier
    if isinstance(backend, inference.Regressor):
        recorder = backend.compiled = _Recorder(backend.compiled)
        predict = backend.predict_from_bytes

        def recording_predict(image_bytes):
            recorder.first = None
            result = predict(image_bytes)
            positions[hashlib.sha256(image_bytes).hexdigest()] = 10.0 / (1.0 + math.exp(-recorder.first))
            return result

        backend.predict_from_bytes = recording_predict
    return positions


def crop_record(prediction: dict, image_bytes: bytes, positions: dict[str, float]) -> dict:
    digest = hashlib.sha256(image_bytes).hexdigest()
    record = {"class": str(prediction["class"]), "confidence": round(float(prediction["confidence"]), 6)}
    if digest in positions:
        record["position"] = round(positions[digest], 6)
    elif "value" in prediction:
        record["position"] = prediction["value"]
    if "error" in prediction:
        record["error"] = prediction["error"]
    return record


def align_frames(config: dict, inputs: Path, frames: list[Path]) -> tuple[dict, list[float]]:
    """Crops per frame. Alignment does not depend on the setup, so it runs once."""
    pipeline = ImagePipeline(config)
    if len(config.get("detection", {}).get("markers") or []) >= 2:  # the service would look for the templates in /data
        paths = [inputs / f"marker_{i}.jpg" for i in (1, 2)]
        pipeline._marker_templates = [cv2.imread(str(p), cv2.IMREAD_GRAYSCALE) for p in paths]
        if any(m is None for m in pipeline._marker_templates):
            raise FileNotFoundError("The config has markers, but marker_1.jpg or marker_2.jpg is missing")
    aligned, durations = {}, []
    for frame in frames:
        start = time.perf_counter()
        crops, alignment = pipeline.process_whole_image(frame.read_bytes())
        durations.append((time.perf_counter() - start) * 1000)
        aligned[frame] = crops, dataclasses.replace(alignment, image=None, homography=None)
    return aligned, durations


async def replay(config: dict, frames: list[Path], aligned: dict, start_value: float, positions: dict) -> list[dict]:
    """Read ``frames`` in order with a fresh service that last accepted ``start_value``."""
    state_file = Path(config["persistence"]["state_file"])
    first = frame_time(frames[0])
    start = {"previous_value": start_value, "last_update_time": (first - timedelta(minutes=1)).isoformat()}
    state_file.write_text(json.dumps({**start, "published_value": start_value}))
    FrameClock.current = first
    config_file = state_file.with_name("config.yaml")
    config_file.write_text(yaml.safe_dump(config))
    service = watermeter_service.WatermeterService(str(config_file))

    current: dict = {}
    run_inference = service.run_inference

    async def fetch():
        return current["frame"].read_bytes()  # the service compares them to notice a repeated image

    async def recording_inference(images):
        current["predictions"] = await run_inference(images)
        return current["predictions"]

    service.fetch_whole_image = fetch
    service.process_whole_image = lambda _image: aligned[current["frame"]]
    service.run_inference = recording_inference

    records = []
    for frame in frames:
        FrameClock.current = frame_time(frame)
        current.update(frame=frame, predictions={})
        state = await service.process_reading()
        status = "accepted" if state["status"] in ("ok", "warning") else state["status"]
        record = {
            "status": status,
            "accepted": service.previous_value if status == "accepted" else None,
            "published": service._state.published_value,
            "crops": {
                crop_id: {
                    **crop_record(p, p["image_bytes"], positions),
                    "sha256": hashlib.sha256(p["image_bytes"]).hexdigest(),
                }
                for crop_id, p in current["predictions"].items()
            },
        }
        if status == "rejected":
            record.update(rejected=state["last_rejected_value"], reasons=state["last_rejected_reasons"])
        elif status == "waiting":
            record.update(rejected=state["total_value"], reasons=[str(w) for w in state["warnings"]])
        elif status != "accepted":
            record["reasons"] = [str(w) for w in state["warnings"]]
        records.append(record)
    return records


# --- timing and conditions ------------------------------------------------------------------------------------------


def measure(model_type: str, crops: list[tuple[str | None, bytes]], runs: int) -> dict:
    """Milliseconds per crop including decoding and scaling: median of ``runs`` passes after one warm-up pass."""
    step = max(1, len(crops) // TIMING_CROPS)
    sample = crops[::step][:TIMING_CROPS]
    service = inference.get_inference_service()
    passes = []
    for _ in range(runs + 1):
        start = time.perf_counter()
        for crop_id, image_bytes in sample:
            service.predict_from_bytes(model_type, image_bytes, image_id=crop_id)
        passes.append(round((time.perf_counter() - start) * 1000 / len(sample), 3))
    return {"median_ms_per_crop": statistics.median(passes[1:]), "passes": passes[1:], "crops": len(sample)}


def devices() -> dict:
    """Where the loaded models really run (AUTO hides that) and with how many threads."""
    result = {}
    service = inference.get_inference_service()
    for name, backend in (("digits", service.digits_classifier), ("arrows", service.arrows_classifier)):
        compiled = getattr(backend, "compiled", None)
        compiled = getattr(compiled, "_compiled", compiled)
        if compiled is None:
            continue
        for prop in ("EXECUTION_DEVICES", "INFERENCE_NUM_THREADS"):
            with contextlib.suppress(Exception):  # AUTO does not support every property
                result[f"{name}_{prop.lower()}"] = str(compiled.get_property(prop))
    return result


def cpu_model() -> str:
    with contextlib.suppress(OSError):
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor()


# --- run ------------------------------------------------------------------------------------------------------------


def run(inputs: Path, device: str, timing_runs: int, notes: dict[str, str]) -> dict:
    inputs = inputs.resolve()
    spec = json.loads((inputs / "spec.json").read_text())
    raw_config = yaml.safe_load((inputs / "config.yaml").read_text())
    raw_config["inference"]["device"] = device

    names = [f"setup {s['name']}" for s in spec["setups"]] + [f"crops {s['name']}" for s in spec["crop_setups"]]
    names += [f"sequence {s['name']}" for s in spec["sequences"]]
    if len(set(names)) != len(names):
        raise ValueError("Names in spec.json must be unique")
    sequences = {s["name"]: sorted((inputs / s["frames"]).rglob("*.jpg"), key=frame_time) for s in spec["sequences"]}
    crop_files = {
        t: sorted(p for p in (inputs / "crops" / t).rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES)
        for t in ("digits", "arrows")
    }
    for name, files in {**sequences, **{s["name"]: crop_files[s["model_type"]] for s in spec["crop_setups"]}}.items():
        if not files:
            raise FileNotFoundError(f"No images for {name}")

    manifest = {p.relative_to(inputs).as_posix(): file_hash(p) for p in sorted(inputs.rglob("*")) if p.is_file()}
    code = code_hash()  # now, not at the end: the files could be edited during a long run
    load_before = os.getloadavg()
    timing: dict = {}
    frame_results: dict = {}
    crop_results: dict = {}
    used_devices: dict = {}

    logging.disable(logging.CRITICAL)
    try:
        with replay_environment(inputs), tempfile.TemporaryDirectory() as state_dir:
            base = isolated_config(raw_config, Path(state_dir))
            threshold = float(base["inference"]["confidence_threshold"])
            all_frames = [f for files in sequences.values() for f in files]
            aligned, durations = align_frames(base, inputs, all_frames)
            timing["alignment"] = {"median_ms_per_frame": round(statistics.median(durations), 1)}
            print(f"{len(all_frames)} frames aligned", flush=True)

            for setup in spec["setups"]:
                name = setup["name"]
                config = setup_config(base, inputs, setup.get("inference", {}))
                positions = load_backends(config)
                used_devices[name] = devices()
                frame_results[name] = {}
                for sequence in spec["sequences"]:
                    frames = sequences[sequence["name"]]
                    records = asyncio.run(replay(config, frames, aligned, sequence["start_value"], positions))
                    frame_results[name][sequence["name"]] = {
                        f.relative_to(inputs).as_posix(): r for f, r in zip(frames, records)
                    }
                if timing_runs:
                    for kind in ("digits", "arrows"):
                        sample = [(i, b) for c, _ in aligned.values() for i, (b, t) in (c or {}).items() if t == kind]
                        if sample:
                            timing[f"setup {name}, {kind}"] = measure(kind, sample, timing_runs)
                print(f"setup {name} done", flush=True)

            for setup in spec["crop_setups"]:
                name, kind = setup["name"], setup["model_type"]
                positions = load_backends(setup_config(base, inputs, setup.get("inference", {})))
                used_devices[f"crops {name}"] = devices()
                service = inference.get_inference_service()
                items = {}
                paths = crop_files[kind][:: setup.get("every", 1)]
                sample = [(None, p.read_bytes()) for p in paths]
                for path, (_, image_bytes) in zip(paths, sample):
                    try:
                        prediction = service.predict_from_bytes(kind, image_bytes)
                    except Exception as e:  # same handling as WatermeterService.run_inference
                        prediction = {"class": "ERROR", "confidence": 0.0, "error": str(e)}
                    record = crop_record(prediction, image_bytes, positions)
                    items[path.relative_to(inputs / "crops").as_posix()] = record
                crop_results[name] = {"model_type": kind, "items": items}
                if timing_runs:
                    timing[f"crops {name}"] = measure(kind, sample, timing_runs)
                print(f"crops {name} done", flush=True)
    finally:
        logging.disable(logging.NOTSET)

    return {
        "format": FORMAT,
        "inputs": {"code": code, "files": manifest},
        "confidence_threshold": threshold,
        "conditions": {
            "openvino": ov.__version__,
            "python": platform.python_version(),
            "opencv": cv2.__version__,
            "numpy": np.__version__,
            "device": device,
            "devices": used_devices,
            "cpu": cpu_model(),
            "cpus_available": len(os.sched_getaffinity(0)),
            "load_before": load_before,
            "load_after": os.getloadavg(),
            "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "notes": notes,
        },
        "timing": timing,
        "frames": frame_results,
        "crops": crop_results,
    }


# --- compare --------------------------------------------------------------------------------------------------------


class NotComparable(Exception):
    """The two results were not recorded from the same inputs."""


def check_inputs(old: dict, new: dict) -> None:
    if old.get("format") != FORMAT or new.get("format") != FORMAT:
        raise NotComparable(f"result format {old.get('format')} and {new.get('format')}, expected {FORMAT}")
    if old["inputs"]["code"] != new["inputs"]["code"]:
        raise NotComparable("the script or the service code differs; record both results with the same code")
    a, b = old["inputs"]["files"], new["inputs"]["files"]
    changed = sorted(name for name in a.keys() | b.keys() if a.get(name) != b.get(name))
    if changed:
        raise NotComparable(f"{len(changed)} input file(s) differ, e.g. {', '.join(changed[:5])}")
    if old["confidence_threshold"] != new["confidence_threshold"]:
        raise NotComparable("the confidence threshold differs")


def arrow_position(record: dict) -> float | None:
    value = float(record.get("position", record["class"]))
    return value if math.isfinite(value) else None


def arrow_distance(a: float, b: float) -> float:
    """Distance on the dial, where 10 is 0 again."""
    diff = abs(a - b) % 10
    return min(diff, 10 - diff)


class Report:
    """Differences (fail the comparison) and numbers for the summary."""

    def __init__(self):
        self.differences: list[str] = []
        self.compared = {"digits": 0, "arrows": 0, "frames": 0, "accepted totals": 0}
        self.max_arrow_distance = 0.0
        self.max_confidence_change = 0.0
        self.low_confidence_digit_changes = 0
        self.rounded_arrow_changes = 0
        self.changed_crops = 0
        self.rejected_total_changes = 0

    def keys(self, where: str, old: dict, new: dict) -> list[str]:
        """Keys of both; every other key is a difference."""
        for key in old.keys() - new.keys():
            self.differences.append(f"{where}: {key} is missing in the new result")
        for key in new.keys() - old.keys():
            self.differences.append(f"{where}: {key} is only in the new result")
        return [key for key in old if key in new]

    def crop(self, where: str, kind: str, old: dict, new: dict, threshold: float) -> None:
        self.compared[kind] += 1
        if "ERROR" in (old["class"], new["class"]):
            self.differences.append(f"{where}: inference error ({old['class']} -> {new['class']})")
            return
        self.max_confidence_change = max(self.max_confidence_change, abs(old["confidence"] - new["confidence"]))
        self.changed_crops += old.get("sha256") != new.get("sha256")
        text = f"{old['class']} ({old['confidence']:.3f}) -> {new['class']} ({new['confidence']:.3f})"
        if kind == "digits":
            if old["class"] != new["class"]:
                if max(old["confidence"], new["confidence"]) >= threshold:
                    self.differences.append(f"{where}: digit {text}")
                else:
                    self.low_confidence_digit_changes += 1
            return
        self.rounded_arrow_changes += old["class"] != new["class"]
        a, b = arrow_position(old), arrow_position(new)
        if a is None or b is None:
            if a is not b:
                self.differences.append(f"{where}: arrow {text}")
            return
        distance = arrow_distance(a, b)
        self.max_arrow_distance = max(self.max_arrow_distance, distance)
        if distance > ARROW_LIMIT + EPSILON:
            self.differences.append(f"{where}: arrow {a:.4f} -> {b:.4f}, {distance:.4f} apart")

    def frame(self, where: str, old: dict, new: dict, threshold: float) -> None:
        self.compared["frames"] += 1
        for result, record in (("old", old), ("new", new)):
            if record["status"] not in FRAME_STATUSES:
                self.differences.append(f"{where}: status {record['status']} in the {result} result")
        for key in ("status", "accepted", "published"):
            if old[key] != new[key]:
                self.differences.append(f"{where}: {key} {old[key]} -> {new[key]}")
        self.compared["accepted totals"] += old["status"] == new["status"] == "accepted"
        self.rejected_total_changes += old.get("rejected") != new.get("rejected")
        for crop_id in self.keys(where, old["crops"], new["crops"]):
            kind = "digits" if crop_id.startswith("digit_") else "arrows"
            self.crop(f"{where} {crop_id}", kind, old["crops"][crop_id], new["crops"][crop_id], threshold)


def compare(old: dict, new: dict) -> Report:
    check_inputs(old, new)
    report, threshold = Report(), old["confidence_threshold"]
    for setup in report.keys("setups", old["frames"], new["frames"]):
        sequences_old, sequences_new = old["frames"][setup], new["frames"][setup]
        for sequence in report.keys(setup, sequences_old, sequences_new):
            a, b = sequences_old[sequence], sequences_new[sequence]
            for frame in report.keys(f"{setup}/{sequence}", a, b):
                report.frame(f"{setup}/{frame}", a[frame], b[frame], threshold)
    for setup in report.keys("crop setups", old["crops"], new["crops"]):
        a, b = old["crops"][setup], new["crops"][setup]
        for item in report.keys(f"crops {setup}", a["items"], b["items"]):
            report.crop(f"crops {setup}/{item}", a["model_type"], a["items"][item], b["items"][item], threshold)
    for what, count in report.compared.items():
        if not count:
            report.differences.append(f"no {what} compared")
    return report


def describe(result: dict) -> str:
    c = result["conditions"]
    return f"OpenVINO {c['openvino']}, Python {c['python']}, OpenCV {c['opencv']}, {c['device']}, {c['recorded_at']}"


def print_report(old: dict, new: dict, report: Report) -> None:
    print(f"old: {describe(old)}\nnew: {describe(new)}")
    print("compared: " + ", ".join(f"{count} {what}" for what, count in report.compared.items()))
    print(f"largest arrow distance: {report.max_arrow_distance:.4f} (limit {ARROW_LIMIT})")
    print(f"largest confidence change: {report.max_confidence_change:.4f}")
    print(f"within the limits, for information: {report.rounded_arrow_changes} rounded arrow values changed, ", end="")
    print(f"{report.low_confidence_digit_changes} digits below the threshold changed, ", end="")
    print(f"{report.rejected_total_changes} rejected totals changed, ", end="")
    print(f"{report.changed_crops} crops of frames not byte-identical")
    print("time (old -> new, median):")
    for name in [n for n in old["timing"] if n in new["timing"]]:
        key = next(k for k in old["timing"][name] if k.startswith("median"))
        print(f"  {name}: {old['timing'][name][key]} -> {new['timing'][name][key]} {key[len('median_'):]}")
    for difference in report.differences[:MAX_EXAMPLES]:
        print(f"DIFFERENT {difference}")
    if len(report.differences) > MAX_EXAMPLES:
        print(f"... and {len(report.differences) - MAX_EXAMPLES} more")
    print("FAILED" if report.differences else "OK: within the limits")


# --- command line ---------------------------------------------------------------------------------------------------


def count_errors(result: dict) -> tuple[int, int]:
    """Failed and all predictions, plus frames that ended in an error."""
    frames = [r for sequences in result["frames"].values() for frames in sequences.values() for r in frames.values()]
    crops = [c for frame in frames for c in frame["crops"].values()]
    crops += [c for setup in result["crops"].values() for c in setup["items"].values()]
    failed = sum(c["class"] == "ERROR" for c in crops)
    failed += sum(f["status"] not in FRAME_STATUSES for f in frames)
    return failed, len(crops) + len(frames)


def print_summary(result: dict) -> None:
    print(describe(result))
    for setup, sequences in result["frames"].items():
        for sequence, frames in sequences.items():
            counts: dict[str, int] = {}
            for record in frames.values():
                counts[record["status"]] = counts.get(record["status"], 0) + 1
            totals = [r["accepted"] for r in frames.values() if r["accepted"] is not None]
            span = f", {totals[0]:.4f} to {totals[-1]:.4f}" if totals else ""
            print(f"  {setup}/{sequence}: {len(frames)} frames, {counts}{span}")
    for setup, crops in result["crops"].items():
        print(f"  crops {setup}: {len(crops['items'])} {crops['model_type']}")
    for name, values in result["timing"].items():
        print(f"  time {name}: {values}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="record predictions, totals and timing")
    run_parser.add_argument("--inputs", type=Path, required=True)
    run_parser.add_argument("--output", type=Path, required=True)
    run_parser.add_argument("--device", default="CPU")
    run_parser.add_argument("--timing-runs", type=int, default=5, help="passes per model; 0 skips the timing")
    run_parser.add_argument("--note", action="append", default=[], metavar="KEY=VALUE", help="e.g. image_size=...")
    compare_parser = commands.add_parser("compare", help="compare two records")
    compare_parser.add_argument("old", type=Path)
    compare_parser.add_argument("new", type=Path)
    args = parser.parse_args(argv)

    if args.command == "run":
        if args.output.exists():
            parser.error(f"{args.output} already exists")
        result = run(args.inputs, args.device, args.timing_runs, dict(note.split("=", 1) for note in args.note))
        args.output.write_text(json.dumps(result, indent=1, allow_nan=False))
        print_summary(result)
        failed, total = count_errors(result)
        if failed:
            print(f"FAILED: {failed} of {total} predictions and frames failed")
        return 1 if failed else 0

    old, new = json.loads(args.old.read_text()), json.loads(args.new.read_text())
    try:
        report = compare(old, new)
    except NotComparable as e:
        print(f"NOT COMPARABLE: {e}")
        return 2
    print_report(old, new, report)
    return 1 if report.differences else 0


if __name__ == "__main__":
    raise SystemExit(main())
