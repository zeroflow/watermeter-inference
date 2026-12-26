# Design

## Context

- The correction counted signals: previous value, expected flow, two comparisons with the neighbours. The first two both rest on the last value, so together they reached the default of two votes.
- An unclear digit is already settled by the dials and the last value (`whole_number.py`), which refuses if several numbers are possible. A corrected digit never counted as read, because its new confidence is below the limit for a clear digit.
- `inference.py` took the kind of a dial model from `metadata.json`, then from the file name, and assumed a classifier otherwise. The softmax of a single output is always 100 % for the first class.

## Goals / Non-Goals

**Goals:** a correction never hides that the last value is wrong and never overrules a clear digit; a damaged, missing or contradicting metadata file never gives wrong readings.

**Non-Goals:** more corrections; judging the quality of a model.

## Decisions

### D1: Only the image is a reason for a correction

A dial is corrected if all of this is true: it is unsure (`confidence_threshold`), the dial before it is sure (`cross_arrow_confidence_gate`), the two contradict each other, and an alternative of the model fits. "Contradict" is the limit that the pipeline already uses for its finding (`PAIR_INCONSISTENCY`, 0.35 of a step).

Why this is enough: a reading whose dials fit together is never changed, whatever the last value is. The first dial and the digits have no dial before them, so an error of 0.1 m³ or 1 m³ is treated exactly as with the correction off.

| Alternative | Why not |
|---|---|
| Count previous value and flow as one signal | With `min_signal_agreement: 1` it still corrects alone. With 2 it needs a neighbour, and the old comparison is wrong for dials read in whole steps: it saw a contradiction whenever the next dial stood at 5 or more |
| Never touch a clear digit, keep the rest | Dials have no notion of "clear", and 0.1 m³ stays hidden |
| Keep digits, corrected by the image only | The dials say nothing about a digit beyond what `whole_number.py` already does |
| Remove the setting | Existing configs have it, and it still helps with dials read from the wrong end of the needle |

Dials read in steps of 0.5 or more are left out: a 3 can be anything up to 4, so it says nothing about the next dial. Regression models and the geometric modes have no alternatives. So only own dial models with 50 or 100 classes are left, and the README says so.

The two comparisons of the old code rested on the same dial, so there is nothing to count any more. `min_signal_agreement` and `rate_tolerance_factor` stay in the schema as "Not used any more" and leave the shipped config. The other keys, defaults and the behaviour without the section stay.

### D2: The outputs decide what a model is

`model_outputs.py` reads the number of outputs from the model. A dial model with one output is a regressor. Everything else is a classifier and needs one class per output. `training_mode` and the file name are not asked any more, so models without metadata need no special case.

The classes come from the config, as before, and are checked:

| Outputs and lists | Result |
|---|---|
| As many outputs as classes in the config, metadata equal, without a list, damaged or missing | used |
| Digits, 10 outputs, config 0 to 9 and NAN | used as 0 to 9: the start model and old ones do not know NAN. Not with a damaged file, because then a digit nobody labelled may be missing instead |
| Another number of outputs | refused |
| Metadata lists as many classes as outputs, but others or in another order | refused: one of the two lists is wrong, and nothing says which |

`3` and `3.0` are the same dial class. A list in the metadata that does not fit the outputs is ignored, because the shipped start model has one.

Reading the wrong list silently from the metadata instead was not chosen: the config is what the owner sees and edits.

### D3: A refused model is named at once

`InferenceService.refusals` holds the reason per type. The health result gets the reason `model_refused`, directly after an unfinished setup, because no reading can run. A missing file stays "no recognition models are loaded" as in a new install. A model that OpenVINO cannot load is named too; its error is only in the log, because it can contain paths.

### D4: Metadata is written as a whole

All places use `write_json` from `json_files.py`. It creates files that only their owner can read. `metadata.json` was readable for everybody on the host, so it stays that way (`shared`).

### D5: A damaged file stays visible

`list_models` lists it with the status `damaged`. The page offers the log and deleting, not activating, archiving or a benchmark. Archiving would replace the file by an almost empty one. Activating is refused with a message, because the classes and image size of the model before would stay in the config.

## Risks

- A sure but wrong dial makes the correction change a right, unsure one after it, by up to 0.05 m³. Accepted: the setting is off by default.
- Without metadata, a model with the right number of outputs but other classes is not noticed (BL-143).
- An install with a class list edited by hand can be refused after the update. The problem names the list; README.
