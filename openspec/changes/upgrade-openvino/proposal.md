# Proposal

## Why

The published image runs OpenVINO 2025.0.0 on Python 3.10, while local tests run 2025.4.1 on Python 3.12, so tests do not cover what users run. Python 3.10 is end of life, and OpenVINO 2026.5 no longer supports it.

## What Changes

- Base image: `openvino/ubuntu24_runtime:2026.5.1` with Python 3.12, instead of `ubuntu22_runtime:2025.0.0`.
- The same OpenVINO 2026.5 range in the image, local requirements and CI.
- Readings with existing models are compared before and after the upgrade.
- **BREAKING**: OpenVINO 2026 needs a CPU with AVX2. Older low-power CPUs without it can no longer run the image. The container says so clearly instead of crashing. These CPUs are no longer supported; there is no separate image for them.

## Capabilities

### New Capabilities
- `runtime-compatibility`: supported hardware and stability of existing models across runtime updates.

### Modified Capabilities

None.

## Assumptions

- **The image runs OpenVINO 2025.0.0 and Python 3.10.12.** Verified by running the current image.
- **2026.5 drops Python 3.10 and needs AVX2.** Verified in the 2026.5.0 release notes; the PyPI package requires Python 3.11 or newer.
- **The app does not use removed APIs.** Verified: the package uses `openvino` directly (`Core`, `convert_model`, `save_model`), not `openvino.runtime`.
- **How many users have a CPU without AVX2.** Unknown.

## Out of Scope

- Support for CPUs without AVX2. Whoever needs it can backport to an older OpenVINO.
- INT8 models (BL-64), ONNX Runtime (BL-67), and a separate inference-only image.
- Retraining models.

## Impact

- `Dockerfile`, `docker-entrypoint.sh`, `requirements.txt`, both `ci.yml` files, `README.md`, `DOCKER.md`.
- Every user downloads a new base image. Intel GPU users get newer drivers.
