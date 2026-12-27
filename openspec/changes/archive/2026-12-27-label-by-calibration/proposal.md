# Proposal

## Why

Own dial images make a dial model better, but somebody has to label them. With calibrated dials the app can read the archived camera images itself. In a comparison on one meter, RepVGG A0 had a mean error of 0.20 dial units without own images and 0.10 with 350 of them labelled by the calibration. The owner agreed that these images go into the training without anybody looking at each one.

## What Changes

- A new part *Label dials by the calibration* under *Add data* on the Training page. One button works through the raw archive in the background and saves each different view of a dial as a labelled image. The page shows the progress and, for each dial, what was added and what was left out.
- Doubtful readings are left out: no fitting calibration, too little needle colour, low confidence, or a contradiction to the next faster dial. If a dial contradicts it in most images, the page says that its calibration does not fit.
- The images are marked in their file name. The page counts them and can delete them all. Images that a person labelled are never touched.
- An image that a person sends back to labelling loses the mark, so it counts as labelled by hand afterwards.
- After a new calibration, the page says how many images still have values of the old one. The next run replaces them.

No **BREAKING** changes, no new setting, no new dependency.

## Assumptions

- The archive holds whole camera images as fetched, one folder per day: `_archive_raw_image` in `watermeter_service.py`. They can be cut with today's regions.
- `CalibratedArrowDetector` falls back to the uncorrected method without an error if a dial has no fitting calibration. Its answer has no `value` then (seen in a measurement, and in the code).
- Regression training uses the exact value from the file name, classification the class folder: `labelled_dial_value` in `image_filter.py`, from `collect-many-images`, which this change needs.
- Training lists its images at the start and opens them later, so deleting images during a training would break it: `RegressionArrowDataset` in `training_core.py`.
- Everything was measured on one meter. Other meters are unverified.

## Out of scope

- Digits. The calibration does not read them.
- Labelling by itself, without the button.
- Correcting a slow dial by the faster one instead of leaving it out, and better calibrations (see design D3).
- Labelling the waiting images of the collection by the calibration.
- The archive itself: `alignment.archive_raw_images` stays off in the shipped config.

## Capabilities

### New Capabilities

- `calibrated-labels`: which archived dial images are labelled by the calibration, which are left out, how the owner starts, follows and removes them, and what happens after a new calibration or a correction by hand.

### Modified Capabilities

None. The limits for this job are part of the new capability.

## Impact

- Code: new `archive_labels.py` and `routes/archive_labels.py`; small changes in `mislabel_detector.py`, `routes/models.py` and `training_import.py` (mark removed), `training_manager.py` and the routes for training and calibration (refused during a run), the Training page and its script.
- API: start, stop, status and delete under `/api/training-data/calibrated`.
- Data: new files in `arrows/ground_truth/<class>/`. Older versions read them as normal labelled images.
- Docs: README, backlog (BL-150).
