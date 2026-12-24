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

## Results

### Comparison (D2), 2026-12-24
OpenVINO 2025.0.0 with Python 3.10 and NumPy 2.2.6 against OpenVINO 2026.5.1 with Python 3.12 and NumPy 2.5.5. OpenCV 4.14.0, the service code, the inputs and the CPU (Intel Core i5-12600H, 8 threads) are the same.

| Compared | Items | Result |
|---|---|---|
| Labelled digit crops and digits in frames | 27588 | same class everywhere, also below the threshold |
| Labelled arrow crops and arrows in frames | 24415 | largest distance 0.000001 (limit 0.05), no rounded value changed |
| Frames (895 frames in 4 arrow modes) | 3580 | same status; 2603 accepted and all rejected totals identical |

About 1500 of the recorded numbers differ, all by at most 0.000001, so the runtime did change. Two runs of the old image do not differ in any prediction.

Limits of this record:
- CPU only. The host has no render device, so GPU inference with the new drivers is untested.
- The classifier arrow mode had only the weak bootstrap model, which accepts 43 of the 895 frames. Its predictions are the same, but few of its totals are accepted ones.

Time per crop, three alternating runs per image: the median over all models and modes is unchanged; single ones are between 8 percent faster and 12 percent slower (0.3 ms, the OpenCV arrow mode, which does not use OpenVINO). The largest arrow model takes 20.6 ms in both images, the alignment 273 and 275 ms per frame. A ResNet-18 training step takes the same time with PyTorch 2.14.1 and 2.15.0 (about 0.23 s).

### Training export (D5), 2026-12-24
Trained, exported, benchmarked and activated through the API of the running service in the new image, with 60 images per digit class and up to 15 per arrow class, ResNet-18 at 64 pixels. The digit classifier has 100 percent validation accuracy in PyTorch and 100 percent in OpenVINO on all 660 images; the arrow regressor is within 0.5 of the true position (0 to 10) for 86 percent (validation) and 88 percent (all 1456 images). With both models active, the service read the test image and accepted the total, also after a restart of the container.
