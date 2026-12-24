# Design

## Context

See proposal.md for motivation. The Ubuntu 24 image differs from the current base in ways that affect the Dockerfile: Python packages live in a virtual environment at `/opt/venv`, and the base may already contain another user with id 1000. Model files are OpenVINO IR (`.xml` and `.bin`).

## Goals / Non-Goals

**Goals:** one OpenVINO version everywhere, with evidence that readings do not change.

**Non-Goals:** performance tuning.

## Decisions

### D1: Ubuntu 24 instead of Ubuntu 22
An Ubuntu 22 image of 2026.5.1 exists, but its Python 3.10 is no longer supported by OpenVINO 2026.5. Ubuntu 24 brings Python 3.12, which CI and the local environment already use.

Alternative: stay on 2025.4.1, which would keep CPUs without AVX2. Rejected as the main line because it receives no further updates. The maintainer decided on 2026-12-24 that these CPUs are not supported any more, so no permanent tag of an older image is published.

### D2: Compare before switching
A script reads a fixed set of archived frames and labelled crops and writes predictions and totals as JSON. It runs in the old and the new image, and a second step compares the files. Limits: same digit class for every crop above the confidence threshold, arrow difference at most 0.05, same accepted totals. Differences are investigated, not averaged away.

The frames are private, so the script is committed and the data and results are not.

### D3: CPU check in the entrypoint
Check for AVX2 in `/proc/cpuinfo` before Python starts, because loading the library could already crash. Print a message that names AVX2 and says that this CPU is not supported, and exit with an error.

### D4: User id
Remove whichever users occupy id 1000 in the base image before creating `watermeter`, instead of naming one user. The `PUID`/`PGID` remap stays as it is.

### D5: Training export
PyTorch, ONNX and `convert_model` change with the environment, so one short training run with export and activation is part of the check.

## Risks / Trade-offs

- [A user's old CPU stops working after an automatic update] → Accepted. Clear message, upgrade note at the top of the README. After `show-reading-health`, Home Assistant also shows the entities as unavailable.
- [GPU inference behaves differently] → Run the comparison on CPU and, if the host has a render device, on GPU.
- [The image grows] → Record the size before and after; more than 20 percent growth needs a reason.

## Migration Plan

No manual steps on a CPU with AVX2. Rollback: use the `sha-` image of an earlier commit. Models and data are unchanged, so both directions work.
