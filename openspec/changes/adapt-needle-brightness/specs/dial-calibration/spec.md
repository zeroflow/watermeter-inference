# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
