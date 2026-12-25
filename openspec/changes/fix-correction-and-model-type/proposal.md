# Proposal

## Why

The readiness review left two majors in which a wrong value is published with the problem off. With the correction on, a last value that is too high turns right readings into itself, so nothing ever reports it (R16). A damaged `metadata.json` makes a regression dial model count as a classifier that reads 0.0 on every dial with a confidence of 100 % (F21).

## What Changes

- The correction only uses the current image. It replaces an unsure dial that contradicts the dial before it. The last value and the expected flow are no reason any more, and digits are not corrected.
- `correction.min_signal_agreement` and `correction.rate_tolerance_factor` stay valid but have no effect. The README says that little use of the correction remains.
- The outputs of a model decide whether it is a regressor or a classifier, not its metadata.
- A classifier whose class list does not fit its outputs or its metadata is refused: new reason `model_refused` in the health result, at once and with the name of the model.
- `metadata.json` is written as a whole or not at all, also after a failed training. A model with a damaged file stays in the model list and cannot be activated.

## Capabilities

### New Capabilities

- `model-files`: what a model file must prove before it is used, and how its metadata is stored.

### Modified Capabilities

- `reading-value`: what a correction may do.
- `reading-health`: a refused model is a problem.

## Impact

- `correction.py`, new `model_outputs.py`, `inference.py`, `model_manager.py`, `training_manager.py`, `health.py`, model list on the Training page, README.
- `predictions[].correction_signals` disappears from `/api/status`.
- Not breaking. Existing configs and models work without edits. Only a model that was read with wrong classes before is refused now; the README has an upgrade note.

## Assumptions

- The start model for digits has 10 outputs while its metadata and the shipped config list 11 classes (read with OpenVINO from `pretrained/`). It has to keep working.
- All 18 models that were looked at state their number of outputs, also with a free batch and image size (same check).
- The config holds the classes of the active model, because activating copies them from the metadata (`ModelManager.activate_model`).

## Out of Scope

- The image size of a model (BL-143) and the benchmark (BL-144).
- Models that are wrong with high confidence.
