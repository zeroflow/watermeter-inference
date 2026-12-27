# Spec Delta

## ADDED Requirements

### Requirement: A calibration that does not fit is named
In the calibrated mode, Home SHALL show a note when a calibrated dial has contradicted the next faster one by 0.2 or more, in the same direction, in 10 readings in a row. The note SHALL name the dial, the difference, when the value becomes wrong and by how much, and link to the Calibration page. It SHALL stay until a new calibration is loaded or the service restarts. It SHALL change neither the status, nor the health result, nor a reading, nor anything sent to Home Assistant.

#### Scenario: Slowest dial 0.27 too low
- **WHEN** the slowest dial is read 0.27 too low in 10 readings in a row
- **THEN** the status is the same as without the note, and the note names A1 and 0.27

#### Scenario: Play of the needles
- **WHEN** dials contradict each other by up to 0.15 all the time, or by more in single readings
- **THEN** there is no note

#### Scenario: The same image again
- **WHEN** the camera sends the same image ten times
- **THEN** it counts as one reading

#### Scenario: New calibration
- **WHEN** a new calibration is loaded
- **THEN** the note disappears and comes back only after 10 further readings that contradict

#### Scenario: Other modes
- **WHEN** the dials are read by a model or by the needle colour only
- **THEN** there is no note
