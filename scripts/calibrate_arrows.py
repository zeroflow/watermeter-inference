"""Compute the arrow calibration (arrows_mode: calibrated) from archived raw frames.

Same computation as POST /api/arrows/calibrate. Inside the DEBUG container (never production):
    docker exec watermeter-dashboard-debug python /app/scripts/calibrate_arrows.py \\
        --config /config/config.yaml --archive-dir /data/raw_archive --out /data/arrow_calibration.json

On the host (paths relative to the repo):
    .venv/bin/python scripts/calibrate_arrows.py --config config_debug/config.yaml \\
        --archive-dir data_debug/raw_archive --reference data_debug/reference_raw.jpg --out /tmp/cal.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from watermeter.archive_labels import frames_since_move  # noqa: E402
from watermeter.arrow_calibration import (  # noqa: E402
    calibrate_from_archive,
    fits_worse,
    load_calibration,
    load_picture,
    save_calibration,
)
from watermeter.camera_position import DATA_DIR, CameraPosition, Picture  # noqa: E402
from watermeter.config_utils import load_config  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--archive-dir", required=True, type=Path)
    ap.add_argument("--out", type=Path, help="write the calibration JSON here (omit for a dry run)")
    ap.add_argument("--reference", type=Path, help="reference_raw.jpg for feature alignment (default /data/...)")
    ap.add_argument("--max-frames", type=int, default=300)
    ap.add_argument(
        "--compare", type=Path, metavar="FILE", help="measure this calibration on the same images; writes nothing"
    )
    args = ap.parse_args()
    if args.compare and args.out:
        ap.error("--compare writes nothing: leave out --out")

    config = dict(load_config(args.config))
    previous = load_calibration(args.compare) if args.compare else None
    camera = CameraPosition(args.reference.parent if args.reference else DATA_DIR)
    if camera.question:
        ap.error("first say on the Calibration page whether the camera was moved")
    picture = camera.picture(config)
    if args.compare and camera.mismatch(load_picture(args.compare) or Picture(), picture):
        ap.error("this calibration was made for another picture, so it cannot be compared")
    files = None
    if camera.since:
        here = {**config, "alignment": {**(config.get("alignment") or {}), "archive_dir": str(args.archive_dir)}}
        files, earlier = frames_since_move(here, camera)
        print(f"{earlier} images from before the camera was moved are left out", file=sys.stderr)
    dials, report = calibrate_from_archive(
        config, args.archive_dir, args.max_frames, args.reference, previous=previous, files=files
    )
    print(json.dumps(report, indent=2))
    if args.compare:
        for rid, pair in (report.get("previous") or {}).get("dials", {}).items():
            print(f"{rid}: contradicts the next dial by {pair['after']:.3f}, {pair['before']:.3f} with {args.compare}")
        print("The new calibration fits clearly worse." if fits_worse(report) else "The new one is not clearly worse.")
    if args.out:
        save_calibration(args.out, dials, report, picture=picture)
        print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
