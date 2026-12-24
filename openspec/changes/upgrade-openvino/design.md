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

The check is a script of its own, `docker-check-cpu.sh`, that takes the path to cpuinfo as an argument. The entrypoint always passes `/proc/cpuinfo`, so tests can use another file and there is no setting that switches the check off. It runs before the entrypoint touches any mounted directory. If the file has no `flags` line, the CPU is unknown: the container warns and starts, so that a CPU with AVX2 is never refused. Virtual machines often hide AVX2, so the message mentions the CPU type of the VM.

### D4: User id
Remove every regular user and group (id 1000 and up) of the base image before creating `watermeter`, instead of naming one user. The build fails if `watermeter` does not get 1000:1000.

Id 1000 alone is not enough: the new base has `ubuntu` at 1000, `openvino` at 1001 and a group `render` at 1002. The old image had nothing but `watermeter` in this range. A leftover entry would make the `PUID`/`PGID` remap fail for its id without a message. The remap itself stays as it is. GPU access is not affected, because the render group of the host is passed in by number.

### D5: Training export
PyTorch, ONNX and `convert_model` change with the environment, so one short training run with export and activation is part of the check.

PyTorch stays below 2.16 in the image, `requirements.txt` and CI. Python 3.10 held the old image at 2.14; with Python 3.12 pip would install 2.16, which removed `torch.jit.trace`. OpenVINO 2026.5.1 and the ONNX export in `training_core.py` both use it, so every export after a training would fail (`tests/export` shows this). Going to 2.16 needs a change of the export code and is a separate task.

## Risks / Trade-offs

- [A user's old CPU stops working after an automatic update] → Accepted. Clear message, upgrade note at the top of the README. After `show-reading-health`, Home Assistant also shows the entities as unavailable.
- [GPU inference behaves differently] → Run the comparison on CPU and, if the host has a render device, on GPU.
- [The image grows] → Record the size before and after; more than 20 percent growth needs a reason. Result: 4.15 GB on disk and 1.07 GB content, before 3.04 GB and 719 MB (+37 and +49 percent). Unpacked, about 620 MB of the growth is in the layers of the OpenVINO base image (NPU driver and compiler, larger GPU drivers, a copy of the installer archive), which this Dockerfile cannot shrink. The rest is mostly a larger PyTorch.

## Migration Plan

No manual steps on a CPU with AVX2. Rollback: use the `sha-` image of an earlier commit. Models and data are unchanged, so both directions work.
