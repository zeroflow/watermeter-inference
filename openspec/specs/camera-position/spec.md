# camera-position Specification

## Purpose

Notices that the camera was moved, so that images and a calibration from an earlier camera position are not used for the present one, and are not given up without need.

## Requirements

### Requirement: A new reference image is compared
When a new reference image is taken, the app SHALL compare it with the images that the calibration and the collected images belong to, and decide whether the camera is unmoved, was moved, or that this is unclear. Settings for lens and rotation MUST NOT influence the decision.

#### Scenario: Other rotation setting, same camera
- **WHEN** the owner changes rotation and lens and takes a new reference image with an unmoved camera
- **THEN** the camera counts as unmoved

#### Scenario: Camera turned, settings adjusted
- **WHEN** the camera was turned by 137 degrees and the rotation setting makes the picture upright again
- **THEN** the camera counts as moved

#### Scenario: Many small steps
- **WHEN** the camera creeps and every new reference image differs from the one before by less than the limit
- **THEN** this is noticed as soon as the sum exceeds the limit

#### Scenario: Comparison fails
- **WHEN** the comparison ends with an error
- **THEN** the new reference image is stored, and the result is unclear

### Requirement: An unmoved camera changes nothing
If the camera is practically unmoved, the app SHALL keep the collected images, the calibration and centres set by hand in use, and SHALL NOT ask or say anything about it.

#### Scenario: New reference image after days of collecting
- **WHEN** a collection has run for five days and the owner takes a new reference image with an unmoved camera
- **THEN** the collection goes on with all its images, and no message appears

### Requirement: A move is named and nothing is deleted
If the camera was moved, the ROI page and the Calibration page SHALL say that calibration and collected images belong to the earlier position, and offer to collect anew. Only starting a new collection SHALL delete the collected images. Labelled training images SHALL stay.

#### Scenario: Camera mounted again
- **WHEN** 895 images are collected and a new reference image shows a clearly moved camera
- **THEN** both pages say that the 895 images are not used, and all of them are still on the disk

#### Scenario: New collection
- **WHEN** the owner then selects "Start collecting"
- **THEN** the old images are deleted, and the new ones belong to the present position

#### Scenario: Nothing collected and not calibrated
- **WHEN** there is neither a calibration nor a collected image
- **THEN** the app neither says nor asks anything

### Requirement: The owner is asked if it is unclear
If the comparison is unclear, the ROI page and the Calibration page SHALL ask whether the camera was moved, also after a reload or restart. Until the answer nothing SHALL be deleted, and calibrating or labelling by the calibration SHALL be refused with the question as the reason.

#### Scenario: Answer yes
- **WHEN** the owner answers that the camera was moved
- **THEN** the same applies as after a move that was noticed

#### Scenario: Answer no
- **WHEN** the owner answers that the camera was not moved
- **THEN** the collected and archived images can be used, and the page offers to calibrate again with them

#### Scenario: Image shows something else
- **WHEN** the new reference image is dark, and the next one shows the earlier position
- **THEN** the question disappears, and everything counts as before

#### Scenario: Answer from an old page
- **WHEN** an answer arrives for a question that has been replaced by another one
- **THEN** it is refused, and the page shows the present question

#### Scenario: Collecting instead of answering
- **WHEN** the owner starts a collection while the question is open
- **THEN** the camera counts as moved, and the question is closed

### Requirement: Returning to an earlier position
If a new reference image shows the position that the calibration or the collected images belong to, these SHALL count again without any step by the owner.

#### Scenario: Turned back
- **WHEN** the camera was moved, two reference images were taken, and a third one shows the old position again
- **THEN** the dials are read with the calibration, and the collected images can be used

### Requirement: Existing installs go on
After the update, a calibration that is in use SHALL stay in use, without any step by the owner. If collected images clearly show another camera position than the reference image, they SHALL count as outdated.

#### Scenario: Update
- **WHEN** an install with a calibration is updated
- **THEN** all dials are read as before, and nothing is asked

#### Scenario: Camera moved before the update
- **WHEN** the collected images show the meter turned by 137 degrees against the reference image
- **THEN** the Calibration page says after the update that they belong to an earlier position

#### Scenario: Camera crept before the update
- **WHEN** the collected images are shifted by half a percent against the reference image
- **THEN** they can be used as before

### Requirement: The state survives faults
The app SHALL know after a restart which position the images and the calibration belong to. After an interruption while a reference image was stored, or if the image was replaced in another way, the next start SHALL compare it. If the state cannot be stored, the earlier reference image SHALL stay.

#### Scenario: Interrupted
- **WHEN** the app ends between storing the state and the reference image
- **THEN** the next start compares the reference image that is there

#### Scenario: Damaged file
- **WHEN** the stored state is damaged
- **THEN** the app starts, no collected image is deleted, and the calibration is only used if its view is recognised again

#### Scenario: Disk full
- **WHEN** the state cannot be stored
- **THEN** the owner gets the reason, and the earlier reference image and calibration stay in use
