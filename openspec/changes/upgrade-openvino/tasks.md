# Tasks

## 1. Baseline

- [ ] 1.1 Write the comparison script (D2) with tests for its limits; verify it runs in the current image and finds no difference between two runs
- [ ] 1.2 Record predictions, totals, inference time and image size with the current image; verify the result file covers digits, all arrow modes in use and at least 200 frames
- [ ] 1.3 Publish a permanent tag for the last image without the AVX2 requirement, after the maintainer agrees; verify it can be pulled

## 2. Switch

- [ ] 2.1 Change the base image, package installation and user creation (D1, D4); verify the image builds and reports OpenVINO 2026.5.1 and Python 3.12
- [ ] 2.2 Add the CPU check to the entrypoint (D3); verify with a faked `cpuinfo` that it stops with the message, and that a normal start is unaffected
- [ ] 2.3 Set the same version range in `requirements.txt` and both `ci.yml` files; verify unit and regression tests pass locally and in CI
- [ ] 2.4 Verify file ownership with default and custom `PUID`/`PGID` on existing directories

## 3. Compare

- [ ] 3.1 Run the comparison in the new image on CPU, and on GPU if available; verify the limits from D2 hold and record the numbers in this change
- [ ] 3.2 Train, export and activate a small model in the new image; verify it reads a frame
- [ ] 3.3 Run `debug_clean.sh`, `oneshot_test.sh` and the integration tests; verify all pass

## 4. Docs

- [ ] 4.1 Add CPU requirements, the last supported tag and the upgrade note to `README.md` and `DOCKER.md` (part of BL-50); verify the documented commands
- [ ] 4.2 Update the debug instance after telling the maintainer; verify the first readings are accepted and match the previous value
