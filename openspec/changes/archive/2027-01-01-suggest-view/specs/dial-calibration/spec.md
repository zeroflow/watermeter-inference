# Spec Delta

## MODIFIED Requirements

### Requirement: Existing calibrations stay valid
A calibration file of an earlier version SHALL give the same readings after the update, without any step by the owner. A calibration from before the tilt could be set SHALL count as made without tilt.

#### Scenario: Update
- **WHEN** an install with a calibration is updated
- **THEN** all dials are calibrated and are read as before

#### Scenario: Tilt set after the update
- **WHEN** an install with a calibration is updated and the owner then saves a tilt
- **THEN** the calibration is not used any more, and the page says that it has to be repeated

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
