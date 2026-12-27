# Spec Delta

## ADDED Requirements

### Requirement: Dials that keep contradicting each other are a problem
In the calibrated mode, the health result SHALL be a problem with the reason `dials_contradict` when a calibrated dial has contradicted the next faster one by 0.35 or more, in the same direction, in 10 readings in a row. The problem SHALL end after 10 readings in a row below this limit or with a new calibration. Readings SHALL still be accepted and published.

#### Scenario: Calibration is off where the needle is now
- **WHEN** the slowest dial contradicts the next one by 0.4 in 10 readings in a row
- **THEN** the health result is a problem that names A1 and A2, on Home and in Home Assistant

#### Scenario: Single misreading
- **WHEN** one reading contradicts by 0.45 and the next ones fit
- **THEN** the health result is not a problem

#### Scenario: Camera fails meanwhile
- **WHEN** the dials contradict each other and the camera then stops answering
- **THEN** the health result names the camera

#### Scenario: New calibration fits
- **WHEN** a new calibration is loaded while the problem is on
- **THEN** the problem ends

### Requirement: The text about contradicting dials says what to do
The text of the problem `dials_contradict` SHALL name both dials, their difference and by how much the value can be wrong. It SHALL say to compare the value with the meter and to calibrate the dials again.

#### Scenario: Second dial
- **WHEN** the second dial causes the problem
- **THEN** the text names A2 and A3 and says that the value can be wrong by 0.01 m³
