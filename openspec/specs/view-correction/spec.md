# view-correction Specification

## Purpose

Corrects the picture of the camera for lens, sideways view and rotation, suggests the values for it, and keeps the saved regions in step with the picture.

## Requirements

### Requirement: The correction can be suggested
The ROI page SHALL offer to calculate the correction from the reference image, and SHALL show the corrected image with the calculated values. It SHALL work before any region is drawn. Nothing SHALL be saved before the owner saves it, and every value SHALL stay adjustable by hand.

#### Scenario: First setup
- **WHEN** the camera is set, no region exists and the owner selects "Suggest"
- **THEN** the sliders show the calculated values, the image is shown corrected, and the saved settings are unchanged

#### Scenario: Cancelled
- **WHEN** the owner cancels after a suggestion
- **THEN** the image is shown with the saved values again

#### Scenario: Adjusted
- **WHEN** the owner changes the rotation after a suggestion and saves
- **THEN** the changed rotation is saved with the other suggested values

### Requirement: No suggestion without a clear result
If the image does not show at least two dials with their scale marks, or the marks do not fit together, the app SHALL suggest nothing, leave the sliders as they are, and say what is missing.

#### Scenario: Housing in the picture
- **WHEN** the reference image shows no dial
- **THEN** the page says that no needles were found and what is needed for them

#### Scenario: One dial
- **WHEN** only one dial is visible
- **THEN** nothing is suggested

#### Scenario: Needles of another colour
- **WHEN** the needles are blue and the needle colour is not set
- **THEN** the page names the needle colour as a possible cause

#### Scenario: Another scale
- **WHEN** the dials have twelve marks
- **THEN** nothing is suggested, and the page says which dials it works for

### Requirement: The owner decides which side is up
Of two results that differ by half a turn, the app SHALL take the one nearer to the present rotation, and the page SHALL offer to turn the image by 180 degrees. If the direction is unsure for another reason, the page SHALL say so and offer a way to turn the image to the other possible directions.

#### Scenario: Camera mounted upside down
- **WHEN** the suggested image is upside down and the owner selects "Turn by 180°"
- **THEN** the image is upright, and lens and tilt are unchanged

### Requirement: A sideways view can be corrected
The app SHALL correct a camera that looks at the meter from the side by two angles. They SHALL apply to readings, calibration, labelling of archived images, the one-shot command and the ROI page alike. Without them every corrected image SHALL be identical to that of earlier versions.

#### Scenario: Update
- **WHEN** an install is updated and its config has no tilt
- **THEN** its corrected images are the same, pixel by pixel

#### Scenario: Camera looks from the side
- **WHEN** the camera looks at the meter from the side by 5 degrees and the owner selects "Suggest"
- **THEN** a tilt is suggested, and the page says that the camera looks from the side

#### Scenario: Camera almost straight
- **WHEN** the camera looks from the side by less than 2 degrees
- **THEN** no tilt is suggested

#### Scenario: Value that cannot be used
- **WHEN** the config contains a tilt of 80 degrees
- **THEN** the setting is named as unusable, and no reading starts until it is corrected

### Requirement: The correction is saved as a whole
Lens, tilt and rotation SHALL be saved together with the regions that depend on them. No reading SHALL use a part of a new correction.

#### Scenario: Reading during the save
- **WHEN** a reading starts while a correction is saved
- **THEN** it uses either all old or all new values

### Requirement: Saved regions follow the picture or have to be checked
When the correction changes, the app SHALL move the saved markers, digits and dials along with the picture if the dials found in the reference image confirm the result. Otherwise it SHALL keep their numbers, and the ROI page SHALL ask to check them until each was saved again, also after a reload or restart. This SHALL hold for values set by hand as well.

#### Scenario: Better values for the same picture
- **WHEN** the regions were drawn on the present reference image and a suggestion is saved
- **THEN** every region shows the same part of the meter as before

#### Scenario: Camera mounted again
- **WHEN** the regions belong to an earlier camera position, and a correction for the new reference image is saved
- **THEN** their numbers are unchanged, and the page asks to check them

#### Scenario: Page reloaded
- **WHEN** regions have to be checked and the owner reloads the page
- **THEN** the page still asks for it

#### Scenario: Meter without dials
- **WHEN** the rotation is changed by hand and the meter has no dials
- **THEN** the numbers of the boxes are unchanged, and the page asks to check them

### Requirement: The calculation does not disturb the app
While a suggestion is calculated, readings and pages SHALL keep working. A second calculation, and one during a training, benchmark or calibration, SHALL be refused with the reason.

#### Scenario: Training is running
- **WHEN** a training is running and the owner selects "Suggest"
- **THEN** the page says that a training is running, and nothing is calculated

#### Scenario: Camera cannot be reached
- **WHEN** the camera cannot be reached and a reference image is stored
- **THEN** the suggestion is calculated from the stored image

#### Scenario: Separate images
- **WHEN** the app fetches one image per digit and dial
- **THEN** the page says that these images are not corrected

### Requirement: A dark picture can be suggested for
If no `value_min` is set and the needles are too dark for the usual limit, the app SHALL try again with a limit that follows the needles before it refuses. An image that gives a suggestion with the usual limit SHALL give the same one as before.

#### Scenario: Dark picture
- **WHEN** the dials and their marks are visible and the needles are darker than the usual limit
- **THEN** a correction is suggested

#### Scenario: Saved regions in a dark picture
- **WHEN** a correction is saved for a dark picture with saved regions that fit
- **THEN** the dials are found and the regions move along

#### Scenario: Dark picture of the housing
- **WHEN** the reference image is dark and shows no dial
- **THEN** nothing is suggested
