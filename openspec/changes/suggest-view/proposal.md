# Proposal

## Why

Rotation and lens are set by eye with sliders, which is fiddly and inexact: the values that were set by hand on one meter left scale marks up to 2.7 pixels off, calculated ones 0.7. A camera that looks at the meter from the side cannot be corrected at all, and a wrong lens value then seems to be the best one.

## What Changes

- New button **Suggest** in the step "Lens and rotation" of the ROI page. It calculates the values from the scale marks of the dials in the reference image, puts them on the sliders and shows the corrected image. Nothing is saved before *Save correction*.
- If the image gives no clear result, the page says what is missing and suggests nothing.
- The image can be upside down afterwards, because the marks look the same. One click turns it by 180 degrees.
- New setting **tilt** in two directions, for a camera that looks from the side. Without it every image stays the same, pixel by pixel.
- Rotation, lens and tilt are saved in one step. Until now a reading could fall between two saves.
- Saved regions move along with the picture if the dials found in it confirm that they fit. Otherwise they keep their numbers and have to be checked. This is now remembered: until now the page forgot it when it was reloaded, and nothing else said so.
- A calibration counts as outdated if the tilt was changed after it, as for rotation and lens today.

## Capabilities

### New Capabilities

- `view-correction`: how the picture of the camera is corrected (lens, tilt, rotation), how the app suggests these values, and what happens to the saved regions when they change.

### Modified Capabilities

- `dial-calibration`: a changed tilt makes a calibration outdated; calibrations from before this setting stay valid.
- `home-reading`: Home names regions that have to be checked after a correction.

## Impact

- New modules `picture_geometry.py` (correction of an image and the way of a point through it) and `view_suggestion.py` (the calculation).
- Changes in `image_pipeline.py`, `camera_position.py`, `config_utils.py`, `config_check.py`, `routes/roi.py`, `calibrated_arrows.py`, `calibration_session.py`, `routes/calibration.py`, `routes/camera_position.py`, `reading_view.py`, the ROI page with its script, `config.yaml`, README.
- New settings, all optional: `detection.tilt_x`, `detection.tilt_y`, `detection.regions_to_check`.
- New routes: `POST /api/roi/suggest-view`, `POST /api/roi/view`. Existing routes stay.
- `scipy` becomes a named requirement. It is in the image already, because scikit-learn needs it, so nothing is added to the image.
- `arrow_calibration.json` and `calibration_collection.json` get two more keys in `picture`. `CALIBRATION_VERSION` stays 1, and earlier versions can still read both files.
- No manual step after the update.

## Assumptions

- All places that correct a picture are `ImagePipeline._apply_geometry` (readings, calibration, labelling of the archive, one-shot command, scripts) and in `routes/roi.py` `_load_corrected_reference`, `fisheye_preview` and `correction_preview`. Checked by searching for the two functions and the two settings.
- After a change of rotation the page marks markers, digits and dials with "Check", but only in the memory of the browser: `outdated` in `roi-config.js`. The numbers of the boxes and the marker images stay unchanged: `save_rotation`.
- `scipy` 1.18.1 is in the image through scikit-learn: checked in a container of an existing image.
- Every number of the design comes from one type of meter with four dials and red needles, mostly with one camera at 1600 x 1200 pixels. Other types are **unverified**.

## Out of Scope

- Finding digits, dials and markers, and drawing their boxes.
- Deciding by itself which side is up.
- Meters without dials, dials with another scale than 0 to 9, needles without a colour of their own. There the sliders stay the only way.
- Correcting the picture by itself when the camera moves, and a suggestion for separately fetched images (`images.process_separate`), which are not corrected at all.
- Proof that readings get better. A first look at 45 images showed no clear change, see the design.
