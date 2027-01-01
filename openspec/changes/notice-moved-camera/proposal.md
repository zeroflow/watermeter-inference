# Proposal

## Why

A camera slipped, was mounted again turned by 137 degrees, and got a new reference image and new regions. "Calibrate now" then worked for 97 seconds on the 895 old images and failed with "no aligned frames". Nothing said that these images belong to the earlier camera position. A smaller move is worse: old images still align, and the calibration can be used although it no longer fits.

## What Changes

- A new reference image is compared with the one that the collected images and the calibration belong to, not with the one fetched last. Lens and rotation settings play no part in this.
- Camera practically unmoved: everything is kept and nothing is said.
- Camera moved: collected images and calibration count as outdated and are not used. The app says so and offers to collect anew. Only "Start collecting" deletes the images, as today.
- Unclear: the app asks whether the camera was moved. The calibration is not used from then on, because it no longer matches the picture in either case. The answer decides whether the collected images can be used for a new one.
- Camera turned back: images and calibration count again.
- A calibration also counts as outdated if rotation or lens were changed after it. Today only a changed box is noticed.
- "Label archived images" and the calibration from the archive use only images since the last move.
- Labelled training images stay.
- If no image can be aligned, the message says what that means and what to do.

## Capabilities

### New Capabilities

- `camera-position`: how the app notices that the camera was moved, what it asks, and what belongs to which position.

### Modified Capabilities

- `dial-calibration`: a calibration, centres set by hand and collected images count only for their own picture or position.
- `calibrated-labels`: only archived images since the last move are labelled.
- `home-reading`: Home names the reason why the dials are read without calibration.

## Impact

- New module `camera_position.py` and a small route module. Changes in `feature_alignment.py`, `calibration_session.py`, `arrow_calibration.py`, `calibrated_arrows.py`, `inference.py`, `recognition.py`, `archive_labels.py`, `watermeter_service.py`, `position_utils.py`, `reading_view.py`, `app.py`, `oneshot.py`, `routes/roi.py`, `routes/calibration.py`, `routes/archive_labels.py`, the scripts and templates of the ROI, Calibration and Training pages, `scripts/calibrate_arrows.py`, README.
- New under `/data`: `camera_position.json` and the folder `camera_views/` with at most four images.
- `arrow_calibration.json` and `calibration_collection.json` get additional keys. `CALIBRATION_VERSION` stays 1, and earlier versions can still read both files.
- No new setting, no new dependency, no manual step after the update.

## Assumptions

- "Start collecting" is the only thing that deletes collected images: `CalibrationSession.start`.
- Both reference images are stored as the camera sent them, before lens and rotation: `_store_reference`, `ImagePipeline._apply_geometry`.
- Only a changed box or crop size makes a calibration stale today: `CalibratedArrowDetector._is_stale`, `_predict_image`.
- Dials read without calibration are named on Home and do not turn on the problem sensor: README, `reading_view._dials`.
- Limits rest on one meter and one camera type with 1600 x 1200 pixels. Other cameras are unverified.

## Out of Scope

- Noticing a move from the running readings, without a new reference image. The aligner corrects small ones, and larger ones already fail the alignment.
- Converting a calibration to another picture by calculation.
- Calibration with separately fetched images (`images.process_separate`), which does not exist today either.
