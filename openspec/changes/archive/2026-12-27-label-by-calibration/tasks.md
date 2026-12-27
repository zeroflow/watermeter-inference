# Tasks

## 1. Labels from a frame

- [x] 1.1 `archive_labels.py`: pick at most 2000 frames, cut the dials with today's regions (without the digits), read them, apply the rules of design D3. Verify with unit tests on synthetic dials (`tests/unit/synthetic_dial.py`): every scenario of "Doubtful readings are left out", a dial without calibration, one single dial, damaged files
- [x] 1.2 Save with `SeenImages` and the name of D2, with the labelled images as seen. Verify with tests: second run adds 0, waiting images do not count, `labelled_dial_value` and `parse_name` give the exact value, position and reading of the new name
- [x] 1.3 Repeat the measurement of the design with the finished module on a copy of the archived frames. Verify 117 images from the October frames and none of dial 1 from the December ones; correct the design if not

## 2. Mark

- [x] 2.1 Count, outdated ones, delete all, and replace at the start of a run. Verify with tests that hand-labelled, uploaded and generated images stay, that a refused run deletes nothing, and that empty class folders go
- [x] 2.2 Remove the mark in `bulk_move_to_input_logic` and `confirm_mislabeled`. Verify with a test through the Label functions: move back, label as 5.2, delete all, run again: the image stays, regression reads 5.2, the old value does not return

## 3. Job

- [x] 3.1 Thread with progress, stop, waiting for readings and rest (D1), started through `job_guard.py`. Verify with tests for each refusal, stop, an error in the middle, and that a reading in progress holds the job
- [x] 3.2 Routes for start, stop, status and delete, in the route inventory. Verify with route tests that they need a login and that the status answers while the archive has 20,000 files
- [x] 3.3 README: a section after "Collecting images" with what is needed, what is left out, the fastest dial, new calibration, correcting instead of deleting; the endpoints. Verify every statement against the tests

## 4. Training page

- [x] 4.1 The part under *Add data* with the texts of D8, progress after a reload, link to the calibration. Verify with page and script tests for each state of the table, no inline styles or scripts

## 5. Integration

- [x] 5.1 Backlog BL-150 done, order in `openspec/config.yaml`, ideas of the design that stay open as backlog items. Verify with `openspec validate label-by-calibration --strict`
- [x] 5.2 Run unit, regression and export tests and ruff. Verify that all pass
- [x] 5.3 Check on a throwaway instance (:8003, own image tag) with a copy of archived frames and a calibration: run, reading during the run, stop, second run, correct one, new calibration, delete all, training afterwards. Not on :8002 before the trial has ended. Verify by the files, the times of the readings and the pages in light, dark and narrow
