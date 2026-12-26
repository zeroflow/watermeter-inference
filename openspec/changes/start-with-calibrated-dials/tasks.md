# Tasks

All values in tests are invented. Containers use names starting with `cal-`, ports 8006 and 8007 and their own image tag.

## 1. Default of new installs (D1)

- [x] 1.1 Shipped `config.yaml`; verify with tests that run `docker-init.sh`: first start gets `calibrated`, existing configs with and without the setting stay byte for byte, and without models only their paths change
- [x] 1.2 Missing setting; verify with a test that the backend, the schema, the pages and the start model note use `model`
- [x] 1.3 Other users of the shipped config: `debug_clean.sh`, `oneshot_test.sh`, integration tests; verify by running both scripts with an own image tag

## 2. Guidance (D2, D3)

- [x] 2.1 Note on Home; verify with tests: each state of the calibration, some dials only, other modes, no dials, same status with and without the note
- [x] 2.2 Missing needle colour on Home, ROI and Calibration page; verify with rendered dials with red and black needles, and that the reading is the same as before
- [x] 2.3 End of the setup, Calibration page without dials, Training page; verify with page tests
- [x] 2.4 README with upgrade note, `DOCKER.md`, comments in `config.yaml`; verify against the behaviour

## 3. Check of the whole

- [x] 3.1 Measure wrong values on archived images before and after the calibration, also with shifted boxes; verify the numbers in design.md
- [x] 3.2 Browser from the first start to an accepted value and a finished calibration, at desktop and phone width; verify with screenshots
- [x] 3.3 Unit and regression tests with both package sets, ruff, `openspec validate --all --strict`
