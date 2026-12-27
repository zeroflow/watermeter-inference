# Tasks

## 1. Filter

- [x] 1.1 Add `image_filter.py`: small picture, position and reading from a file name, comparison (design D1). Verify with unit tests on synthetic dials and digits: every scenario of "Duplicates", names without time or reading, damaged images, names of uncertain and manually sent images
- [x] 1.2 Add the index (D2): filled from `input/` and `ground_truth/`, entries stay after labelling and deleting. Verify with tests for a restart, `dedup_scope: input`, and 20,000 files in under 0.2 s after the first reading
- [x] 1.3 Repeat the measurement of the design with the real module on the archived frames. Verify that it keeps about 130 dials and 6 digits and drops none of the different ones; correct the design if not

## 2. Collection

- [x] 2.1 Rewrite `DataCollector` without limit and counters, with the filter and the exact reading in the name; remove `_training_label`. Verify with tests that 11 different images of one class are kept and that `collection_counts.json` is not touched
- [x] 2.2 Use the shared index in `LowConfidenceCapture`. Verify that an uncertain image that was just collected is not saved twice, and that `dedup_enabled` and `dedup_scope` work
- [x] 2.3 Stop below 2 GB (D4) and show it on the Label page. Verify with tests for stop, recovery, one log line, size 0, uncertain images, and an unchanged reading
- [x] 2.4 Old settings (D5) in the schema, `config_check.py` and `config.yaml`. Verify that a shipped config of the last release and one with unusable old values start without a report
- [x] 2.5 README and DOCKER.md: how to collect (restart needed), what is kept, 2 GB, emptying the folder, downgrade. Verify that no text names the limit or the counters any more

## 3. Clean-up and pruning

- [x] 3.1 Remove the clean-up at the start. Verify that a start leaves all images in place
- [x] 3.2 Button and pruning with the new rule, in threads (D3). Verify that images kept by the collection stay, that median protection works, and that `/api/health` answers within a second during a run over 5,000 images
- [x] 3.3 Remove `image_hash.py` and its tests, and check the texts of the Training and Explore pages against the new rule. Verify that nothing imports it; `.hashes.json` files are still tolerated when a class folder is removed

## 4. Exact dial values

- [x] 4.1 Cut the suggestion on the Label page to a tenth. Verify with tests that 3.47 is suggested as 3.4, 2.97 as 2.9, and accepting it gives that class
- [x] 4.2 One helper for the exact value, used by regression training and benchmark; split by class folder (D6). Verify with tests for an accepted, a corrected and an old name, for discrete steps of 1.0 and 0.1, and that each class still has validation images

## 5. Integration

- [x] 5.1 Backlog: BL-148 and BL-149 done, BL-122 done (the file is gone), BL-150 with the sketch of D7; add the change to the order in `openspec/config.yaml`. Verify with `openspec validate collect-many-images --strict`
- [x] 5.2 Run unit, regression and export tests and ruff. Verify that all pass
- [x] 5.3 Check on a throwaway instance (:8003, own image tag) with the old config of a release: collect, label, restart, delete duplicates, simulated lack of space. Not on :8002 before the trial has ended. Verify by the files and the pages
