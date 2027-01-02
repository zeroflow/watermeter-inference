# dial-calibration Specification

## Purpose

Finds the point around which each needle turns in the camera image, tells the owner how far the result can be trusted, and keeps a good calibration from being replaced by a worse one.

## Requirements

### Requirement: Calculated centres rest on measured ones
If a needle turned too little to measure its centre, the centre SHALL be calculated from the measured centres of the other dials. A centre set by hand SHALL be used for this only if the centre of its own dial could not be measured. For its own dial, a centre set by hand SHALL be used in any case.

#### Scenario: Wrong centre set by hand
- **WHEN** the slowest dial hardly turned, the second dial turned enough, and the centre of the second dial was set by hand 16 px beside the right one
- **THEN** the slowest dial is read right on its whole scale, within 0.2

#### Scenario: Centre set by hand is the only one
- **WHEN** no other centre could be measured and one was set by hand
- **THEN** the calibration uses it for the other dials

### Requirement: A doubtful centre set by hand is named
If a centre set by hand lies so far beside the measured one that readings move by more than 0.1, the Calibration page SHALL name the dial and the distance and say how to return to the automatic centre.

#### Scenario: Centre 16 px off
- **WHEN** a calibration finishes with such a centre for A2
- **THEN** the page names A2 and the button "Use automatic centre", and does not suggest collecting images again

#### Scenario: Small correction
- **WHEN** the centre set by hand is 3 px beside the measured one
- **THEN** the page says nothing about it

### Requirement: The page says where a dial was seen
For a dial with a calculated centre, the Calibration page SHALL say near which numbers the needle was seen while images were collected, and how far readings can be off elsewhere. This SHALL NOT count as a problem.

#### Scenario: A day of normal use
- **WHEN** the slowest dial moved from 4 to 5 during the collection
- **THEN** its card names 4 and 5, and the calibration counts as successful

#### Scenario: Calibration of an earlier version
- **WHEN** the stored calibration does not say where the needle was seen
- **THEN** the page works as before

### Requirement: A clearly worse calibration is not used
A new calibration SHALL be compared with the present one on the same images. If a dial then contradicts the next one by over 0.05 more on average, and by 0.1 or more at all, the present calibration SHALL stay, and the page SHALL give both numbers and name a way to use a new calibration in any case. This SHALL NOT apply after the owner set or released a centre, or for a dial whose box was moved. The page SHALL show both numbers after a successful calibration as well.

#### Scenario: New calibration fits worse
- **WHEN** a dial contradicts by 0.03 with the present calibration and by 0.22 with the new one
- **THEN** readings go on with the present one, and the page says why

#### Scenario: Owner releases a centre
- **WHEN** the owner selects "Use automatic centre"
- **THEN** the new calibration is used in any case

#### Scenario: First calibration
- **WHEN** there is no calibration yet
- **THEN** the new one is used

### Requirement: Existing calibrations stay valid
A calibration file of an earlier version SHALL give the same readings after the update, without any step by the owner. A calibration from before the tilt could be set SHALL count as made without tilt. One that does not say which brightness limit it was made with SHALL be read with 50.

#### Scenario: Update
- **WHEN** an install with a calibration is updated
- **THEN** all dials are calibrated and are read as before

#### Scenario: Tilt set after the update
- **WHEN** an install with a calibration is updated and the owner then saves a tilt
- **THEN** the calibration is not used any more, and the page says that it has to be repeated

#### Scenario: Dark picture after the update
- **WHEN** an install with a calibration, a dark picture and no `value_min` is updated
- **THEN** its dials are read as before until they are calibrated again

### Requirement: A calibration counts only for its picture
A calibration SHALL NOT be used if the reference image has shifted by more than the limit for an unmoved camera, or if rotation, lens or tilt were changed since, even if the boxes of the dials are the same. The dials SHALL then be read as without a calibration, and the Calibration page SHALL name the reason.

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

#### Scenario: Tilt changed
- **WHEN** the owner changes the tilt and keeps rotation, lens and boxes
- **THEN** the calibration is not used, and the page says that it has to be repeated with the collected images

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

### Requirement: A calibration is read as it was made
If no `value_min` is set, a dial SHALL be read with the brightness limit, fixed or adapting, that its calibration was made with. When a new calibration is compared with the present one, each SHALL be measured with its own limit.

#### Scenario: New calibration
- **WHEN** the dials are calibrated without a `value_min`
- **THEN** the limit adapts to the picture in the calibration and in every reading after it

#### Scenario: Setting removed
- **WHEN** the dials were calibrated with `value_min: 30` by this version and the owner then removes the setting
- **THEN** they are read with 30 until they are calibrated again

#### Scenario: Comparison
- **WHEN** a calibration of an earlier version is compared with a new one
- **THEN** the contradictions shown for the earlier one are those of its readings

### Requirement: A calibration that cuts off a needle is named
If a dial is read with the limit of an earlier version and this removes at least a fifth of its needle in the last image, the Calibration page SHALL name the dial and suggest calibrating again. Readings SHALL go on.

#### Scenario: Dark picture
- **WHEN** the limit removes 29 % of the needle of A4
- **THEN** the page names A4 and says that a new calibration takes the dark picture into account

#### Scenario: Setting removed after a calibration by an earlier version
- **WHEN** an earlier version calibrated with `value_min: 30`, the owner removes the setting after the update, and 50 removes at least a fifth of a needle
- **THEN** the dial is read with 50, and the page names it and suggests calibrating again

#### Scenario: Light picture
- **WHEN** the limit removes 10 % of a needle
- **THEN** the page says nothing about it

#### Scenario: Limit set by the owner
- **WHEN** `value_min` is set
- **THEN** the page says nothing about it
