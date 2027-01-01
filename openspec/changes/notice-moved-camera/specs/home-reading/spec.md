# Spec Delta

## ADDED Requirements

### Requirement: The reason for an outdated calibration is named
If the dials are read without their calibration because the camera was moved, the picture has shifted, rotation or lens were changed, or the owner has not yet answered, Home SHALL name this reason in the note about the dials and lead to the Calibration page. The status and the published health SHALL be the same as for dials that were never calibrated.

#### Scenario: Camera moved
- **WHEN** the calibration is outdated because the camera was moved
- **THEN** the note says that the camera was moved and that new images are needed, not that the dials were never calibrated

#### Scenario: Question open
- **WHEN** the owner has not answered whether the camera was moved
- **THEN** the note asks for the answer

#### Scenario: New collection is running
- **WHEN** images are being collected after the move
- **THEN** the note says so and leads to the progress

#### Scenario: Calibrated again
- **WHEN** the dials were calibrated for the present picture
- **THEN** the note is gone
