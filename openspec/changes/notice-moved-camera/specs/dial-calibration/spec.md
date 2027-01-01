# Spec Delta

## ADDED Requirements

### Requirement: A calibration counts only for its picture
A calibration SHALL NOT be used if the reference image has shifted by more than the limit for an unmoved camera, or if rotation or lens were changed since, even if the boxes of the dials are the same. The dials SHALL then be read as without a calibration, and the Calibration page SHALL name the reason.

#### Scenario: Moved camera, same boxes
- **WHEN** the camera was moved and the boxes of the dials were not changed
- **THEN** no dial is read with the old calibration

#### Scenario: Question still open
- **WHEN** it is unclear whether the camera was moved and the owner has not answered
- **THEN** no dial is read with the old calibration, and Home says so

#### Scenario: Rotation changed
- **WHEN** the owner changes the rotation by half a degree and keeps the boxes
- **THEN** the calibration is not used, and the page says that it has to be repeated with the collected images

#### Scenario: Rotation changed back
- **WHEN** the owner sets the earlier rotation again
- **THEN** the calibration is used again

#### Scenario: New reference image during a reading
- **WHEN** a reading was aligned with the old reference image and the new one is stored before the dials are read
- **THEN** this reading uses no calibration

### Requirement: Only images of the present position are used
A calibration SHALL only use collected images of the present camera position and, if made from the archive, archived images since the last move. If none of the images can be aligned, the message SHALL say that they probably show an earlier position and that new ones are needed.

#### Scenario: Calibrate now after a move
- **WHEN** the camera was moved and only old images are there
- **THEN** "Calibrate now" is not available, and the page says why

#### Scenario: No image fits
- **WHEN** a calibration runs and none of 300 images can be aligned
- **THEN** the message says what that means and to collect new images, and names no folder

### Requirement: A move during a collection or calibration
If a move is noticed during a collection, the collection SHALL end without a calibration, and the page SHALL say why. While it is unclear, no image SHALL be added. A calibration that is running when the picture changes SHALL NOT be used.

#### Scenario: Moved
- **WHEN** a new reference image shows a moved camera while images are collected
- **THEN** the collection ends with this reason, and its images stay until a new one is started

#### Scenario: Unclear, then not moved
- **WHEN** the question is open for an hour and the owner answers "no"
- **THEN** the collection goes on with the images it had

#### Scenario: During the calibration
- **WHEN** a new reference image with another view is stored while the calibration runs
- **THEN** its result is discarded, and the page says why

### Requirement: Centres set by hand belong to their picture
A centre set by hand SHALL only be used for the picture it was set in. If a calibration for another picture is saved, the page SHALL name the dials whose centre was dropped.

#### Scenario: Centre from before the move
- **WHEN** the centre of A2 was set by hand, the camera was moved, and the dials are calibrated from new images
- **THEN** the centre of A2 is determined automatically, and the page says that the one set by hand was dropped

#### Scenario: Centre set after the move
- **WHEN** the owner sets a centre after the move and before the first calibration
- **THEN** the calibration uses it
