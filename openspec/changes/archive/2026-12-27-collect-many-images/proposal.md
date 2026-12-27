# Proposal

## Why

The collection of training images keeps almost nothing. In 875 frames of one meter (15 hours, 4 dials and 3 digits) it kept 26 dial images and 25 of the 121 dial positions that occurred. The filter for duplicates compares each image with those of all other dials and positions, by a hash that measures mostly noise. On top of that, each class ends at 10 images, and images that were deleted since still count.

## What Changes

- The limit per class is gone. `inference.data_collection.quota_per_class` stays valid and has no effect.
- Instead the collection stops while less than 2 GB is free where the training images are, and the Label page says so. Uncertain images are saved as before.
- A new filter replaces the hash. An image is a duplicate only if one of the same digit or dial, with the same reading, looks the same. On the same frames it keeps 132 dial images, and no dial position is dropped unless one within 0.05 is kept. Both `dedup_threshold` settings stay valid and have no effect; `dedup_enabled: false` still switches the filter off.
- Uncertain images, the button *Delete duplicates of waiting images* and the pruning of labelled images use the same filter. The clean-up at every start is removed: with the old rule it would delete 119 of the 138 images that the new collection kept.
- A collected dial image keeps the exact reading in its file name (`3.47`). The class stays `3.4`, because classification needs classes that are cut off. Regression trains and is benchmarked with 3.47.
- Training of classification models with steps of 0.1 and 0.2 puts every image into its own class. Rounding errors moved a third of the classes one step down with 0.1.
- The filter no longer reads and writes a file for each image, so a reading does not get slower with the number of images.

No **BREAKING** changes. No file is moved or deleted by the upgrade.

## Assumptions

- The hash cannot tell positions apart: same dial position, median distance 4 to 6 bits; 0.2 to 0.4 apart, 5 to 9 bits (measured, see design).
- Classes of discrete dial models are cut off, not rounded: `_create_arrow_dataset` and `_round_to_arrow_class` in `training_manager.py`, `arrow_bin_width` in `inference.py`.
- The training split groups regression images by target value: `stratified_split_regression` in `training_core.py`.
- An error of the training images never reaches the reading: `TrainingImages.save`, called after the value was published.
- How the filter behaves with other meters and cameras is unverified. It was measured with one meter and with added noise.

## Out of scope

- Dial images that are labelled by the calibration without a person (BL-150). It becomes a change of its own; the design has a sketch.
- Switching the collection on. `enabled` stays `false` in the shipped config, and existing configs keep their value.
- Applying `inference.data_collection` without a restart (BL-95), and the raw archive, which its age already limits.
- Correcting the names or labels of images that were collected before.

## Capabilities

### New Capabilities

- `training-images`: which images of the readings are kept for training, what counts as a duplicate, when collecting stops, and which dial value an image stands for.

### Modified Capabilities

- `reading-loop`: the collection counters no longer exist, so the requirement about damaged statistics no longer names them.

## Impact

- Code: `data_collector.py`, `low_confidence_capture.py`, `training_images.py`, `image_hash.py` (replaced), `app.py`, `routes/models.py`, `routes/label.py`, `training_core.py`, `training_manager.py`, `config_utils.py`, `config_check.py`, `config.yaml`, the Label and Training pages.
- Data: `/data/collection_counts.json` and `.hashes.json` are no longer read or written. They stay where they are.
- Docs: README, DOCKER.md, backlog (BL-122, BL-148, BL-149, BL-150). No new dependency.
