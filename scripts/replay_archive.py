#!/usr/bin/env python3
"""Replay archived frames through the reading rules: how many readings count, and how far off is the published value?

    python scripts/replay_archive.py recognise --archive data_debug/raw_archive --config config_debug/config.yaml \
        --data-dir data_debug --models-dir models_debug --output /tmp/recognised.json
    python scripts/replay_archive.py replay /tmp/recognised.json --every 1 5

Frames are written with ``alignment.archive_raw_images: true``. ``recognise`` aligns and reads them once per dial mode,
which takes a while. ``replay`` runs the result through ``WatermeterService.process_reading`` on a clock that follows
the frames, which takes seconds, so it can be repeated after each change of a rule. To compare with other code, run it
with a checkout of that code as the current directory. Nothing is sent, and the config and data are only read.

``replay`` prints counts and differences, never readings. The file of ``recognise`` contains them: keep it out of git.

Reference is the running median of the totals of one dial mode (``--reference``), so an error that lasts longer than
a few frames in that mode does not show. The replay starts with the reference of the first frame, as if the owner had
entered it; give ``--start-value`` if the first frame does not show the whole number clearly.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import multiprocessing
import statistics
import sys
import tempfile
from collections import Counter
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import yaml

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import compare_inference as ci  # noqa: E402  (also finds the watermeter package, the current directory first)

from watermeter import inference, watermeter_service  # noqa: E402
from watermeter.calibrated_arrows import analog_rois_from_config  # noqa: E402
from watermeter.position_utils import calculate_total  # noqa: E402

MODES = ("calibrated", "model", "opencv")
MEDIAN_FRAMES = 7
WRONG = 0.015  # m³ away from the reference; less is dial noise and use within the median
KEPT = ("id", "class", "confidence", "model", "bin_width", "digit", "error")


# --- recognise ------------------------------------------------------------------------------------------------------


def with_local_paths(config: dict, models_dir: Path) -> dict:
    """The container's model paths, as seen from here."""
    for key in ("digits_model", "arrows_model"):
        name = config["inference"][key]
        config["inference"][key] = str(models_dir / name.removeprefix("/app/models/"))
    calibration = config["inference"].get("calibrated_arrows") or {}
    name = Path(calibration.get("calibration_file", "arrow_calibration.json")).name
    config["inference"]["calibrated_arrows"] = {**calibration, "calibration_file": name}
    config["inference"]["device"] = "CPU"
    return config


def recognise_part(config: dict, data_dir: Path, modes: list[str], frames: list[Path]) -> list[dict]:
    """Predictions per frame and mode. Digits do not depend on the mode and are read once."""
    logging.disable(logging.CRITICAL)  # also in a process of its own
    with ci.replay_environment(data_dir):
        aligned, _ = ci.align_frames(config, data_dir, frames)
        rows = {
            f: {"time": ci.frame_time(f).isoformat(), "image": ci.file_hash(f), "error": aligned[f][1].error_reason}
            for f in frames
        }
        for mode in modes:
            service = inference.InferenceService()
            service.initialize({**config, "inference": {**config["inference"], "arrows_mode": mode}})
            service.update_arrow_rois(analog_rois_from_config(config))
            if not service.models_loaded:
                raise RuntimeError(f"Mode {mode}: models not loaded")
            if mode == "calibrated" and not service.arrows_classifier.calibrated_ids:
                raise RuntimeError("Mode calibrated: the calibration does not fit the config")
            for frame in frames:
                crops, alignment = aligned[frame]
                if not alignment.success:
                    continue
                for kind, key in (("digits", "digits"), ("arrows", mode)):
                    if key in rows[frame]:
                        continue
                    rows[frame][key] = {
                        position: read_crop(service, kind, position, image)
                        for position, (image, crop_kind) in crops.items()
                        if crop_kind == kind
                    }
    return [rows[f] for f in frames]


def read_crop(service, kind: str, position: str, image: bytes) -> dict:
    """As ``WatermeterService.run_inference`` does it."""
    result = service.predict_from_bytes(kind, image, image_id=position)
    return {k: v for k, v in {**result, "id": position, "model": kind}.items() if k in KEPT}


def add_reference(config: dict, rows: list[dict], mode: str, start_value: float | None) -> None:
    totals, previous = [], start_value
    for row in rows:
        if "digits" in row:
            total, _ = calculate_total(config, {**row["digits"], **row[mode]}, previous_value=previous)
            previous = total if total is not None else previous
        totals.append(previous)
    if totals[0] is None:
        raise ValueError("The first frame cannot be read: give --start-value")
    side = MEDIAN_FRAMES // 2
    for i, row in enumerate(rows):
        row["reference"] = statistics.median(totals[max(0, i - side) : i + side + 1])


def recognise(args) -> int:
    frames = sorted(args.archive.rglob("*.jpg"), key=ci.frame_time)
    if not frames:
        print(f"No frames in {args.archive}")
        return 2
    config = with_local_paths(yaml.safe_load(args.config.read_text()), args.models_dir.resolve())
    logging.disable(logging.CRITICAL)
    parts = [frames[i :: args.jobs] for i in range(args.jobs)]
    work = [(config, args.data_dir.resolve(), args.modes, part) for part in parts if part]
    if len(work) == 1:
        results = [recognise_part(*work[0])]
    else:
        with multiprocessing.get_context("spawn").Pool(len(work)) as pool:
            results = pool.starmap(recognise_part, work)
    rows = sorted((row for part in results for row in part), key=lambda row: row["time"])
    add_reference(config, rows, args.reference, args.start_value)
    # Without addresses, logins and paths: the replay needs only the rules and the number of positions
    kept = {k: config[k] for k in ("detection", "plausibility") if k in config}
    args.output.write_text(json.dumps({"config": kept, "modes": args.modes, "frames": rows}, default=float))
    print(f"{len(rows)} frames, {sum('digits' in row for row in rows)} aligned")
    return 0


# --- replay ---------------------------------------------------------------------------------------------------------


async def replay(config_file: Path, state_file: Path, rows: list[dict], mode: str) -> dict:
    """Read ``rows`` in order with a fresh service that last accepted the reference of the first one."""
    clock = ci.FrameClock
    times = [clock.fromisoformat(row["time"]) for row in rows]
    start = rows[0]["reference"]
    state_file.write_text(
        json.dumps(
            {
                "previous_value": start,
                "published_value": start,
                "last_update_time": (times[0] - timedelta(minutes=1)).isoformat(),
            }
        )
    )
    clock.current = times[0]
    service = watermeter_service.WatermeterService(str(config_file))
    aligned = {"success": True, "marker_confidences": [], "failed_marker": None, "error_reason": None}
    published = start

    async def fetch():
        return row["image"].encode()  # the service compares it to notice a repeated image

    async def recognised(_images):
        return {p["id"]: {**p, "image_bytes": b""} for p in (*row["digits"].values(), *row[mode].values())}

    async def send(value, *_args, **_kwargs):
        nonlocal published
        published = value

    service.fetch_whole_image = fetch
    service.process_whole_image = lambda _image: ({"digit_1": (b"", "digits")}, SimpleNamespace(**aligned))
    service.run_inference = recognised
    service._mqtt.publish_to_mqtt = send

    result = {"counts": Counter(), "reasons": Counter(), "longest": 0}
    for name in ("read", "accepted", "published"):
        result[name] = []
    in_a_row = 0
    for row, now in zip(rows, times):
        clock.current = now
        if "digits" not in row:
            result["counts"]["not aligned"] += 1
            continue
        state = await service.process_reading()
        status = "accepted" if state["status"] in ("ok", "warning") else state["status"]
        result["counts"][status] += 1
        kinds = [f["kind"] for f in state["findings"]]
        if status == "accepted":
            result["counts"]["of these moved the baseline"] += "baseline_moved" in kinds
        else:
            reasons = [k for k in kinds if k not in ("low_confidence", "dials_mismatch", "digits_from_dials")]
            result["reasons"][reasons[0] if reasons else "other"] += 1
        in_a_row = 0 if status == "accepted" else in_a_row + 1
        result["longest"] = max(result["longest"], in_a_row)
        if status in ("accepted", "waiting") or state["last_rejected_value"] is not None:
            result["read"].append(state["total_value"] - row["reference"])
        result["accepted"].append(service.previous_value - row["reference"])
        result["published"].append(published - row["reference"])
    return result


def describe(result: dict) -> list[str]:
    counts = ", ".join(f"{k} {v}" for k, v in sorted(result["counts"].items()) if v)
    reasons = ", ".join(f"{k} {v}" for k, v in sorted(result["reasons"].items()))
    lines = [
        counts + (f" ({reasons})" if reasons else "") + f"; longest row without an accepted one {result['longest']}"
    ]
    for name in ("accepted", "published"):
        off = result[name]
        wrong = sum(abs(d) > WRONG for d in off)
        lines.append(
            f"{name} value wrong in {wrong} of {len(off)} frames, "
            f"at most {max(off, default=0):+.3f} / {min(off, default=0):+.3f} m³"
        )
    return lines


def replay_all(args) -> int:
    data = json.loads(args.recognised.read_text())
    modes = args.modes or data["modes"]
    missing = set(modes) - set(data["modes"])
    if missing:
        print(f"Not recognised: {', '.join(sorted(missing))}")
        return 2
    logging.disable(logging.CRITICAL)
    try:
        with tempfile.TemporaryDirectory() as folder, ci.replay_environment(Path(folder)):
            inference._inference_service = SimpleNamespace(models_loaded=True)
            shipped = yaml.safe_load((Path(__file__).resolve().parents[1] / "config.yaml").read_text())
            config = ci.isolated_config({**shipped, **data["config"]}, Path(folder))
            config_file = Path(folder) / "config.yaml"
            config_file.write_text(yaml.safe_dump(config))
            state_file = Path(config["persistence"]["state_file"])
            for every in args.every:
                rows = data["frames"][::every]
                for mode in modes:
                    result = asyncio.run(replay(config_file, state_file, rows, mode))
                    print(f"{mode}, 1 of {every} frame(s): " + "\n  ".join(describe(result)))
    finally:
        logging.disable(logging.NOTSET)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("recognise", help="align and read the frames once, and save the result")
    p.add_argument("--archive", required=True, type=Path)
    p.add_argument("--config", required=True, type=Path)
    p.add_argument("--data-dir", required=True, type=Path, help="with reference_raw.jpg, markers and calibration")
    p.add_argument("--models-dir", required=True, type=Path, help="what the container has as /app/models")
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    p.add_argument("--reference", choices=MODES, default="opencv", help="dial mode of the reference")
    p.add_argument("--start-value", type=float, help="meter value of the first frame")
    p.add_argument("--jobs", type=int, default=1, help="processes; each one uses several cores")
    p.set_defaults(run=recognise)
    p = commands.add_parser("replay", help="run a saved result through the rules")
    p.add_argument("recognised", type=Path)
    p.add_argument("--modes", nargs="+", choices=MODES)
    p.add_argument("--every", nargs="+", type=int, default=[1], help="read only every Nth frame")
    p.set_defaults(run=replay_all)
    args = parser.parse_args(argv)
    if args.command == "recognise" and args.reference not in args.modes:
        parser.error("--reference must be one of --modes")
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
