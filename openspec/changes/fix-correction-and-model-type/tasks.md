# Tasks

All values are invented. Containers use names starting with `fix-`, ports 8003 to 8007 and their own image tag.

## 1. Correction (R16, D1)

- [x] 1.1 Rewrite `correction.py`; verify with sequences through the real service, correction on against off: last value 1 m³ and 0.1 m³ too high, all and some frames unsure, for continuous dials and steps of 0.1 and 1; noisy right readings; and that the sequences with a wrong value fail with the code before
- [x] 1.2 Old settings stay valid; README with upgrade note, shipped config, descriptions in the config editor
- [x] 1.3 Replay the archived frames with the correction on and off and compare every published value with the code before

## 2. Model type and metadata (F21, D2 to D5)

- [x] 2.1 `model_outputs.py`, used by both ways to load models; verify with small real OpenVINO models: cut-off, empty, binary, missing and contradicting metadata, for regressors, classifiers and digit models, and with the shipped start models
- [x] 2.2 Health reason `model_refused`; verify through the real service, and that the last value stays
- [x] 2.3 Write metadata with `write_json` in all places; verify with interrupted writes, also of a failed training
- [x] 2.4 Damaged models in the list, not activated, not archived, not in "Benchmark all"; verify with tests of the manager and the node check of the list
- [x] 2.5 README: section on model files, reason in the health table, upgrade note

## 3. Check of the whole

- [x] 3.1 Throwaway container with copies of real models: a cut-off file of a regression dial model, an empty one of a digit model with a wrong class list
- [x] 3.2 Unit, regression and export tests with both package sets, ruff, `openspec validate --all --strict`
- [ ] 3.3 Report: R16 and F21 fixed; new minor findings in `backlog.md`
