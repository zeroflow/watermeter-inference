# Spec Delta

## ADDED Requirements

### Requirement: A correction rests on the image only
With `correction.enabled`, only a dial that was read unsurely and contradicts the dial before it in the same image SHALL be corrected, and only to an alternative that fits. The last value and the expected flow SHALL NOT be a reason. Digits, the first dial and dials after one that was read in steps of 0.5 or more SHALL NOT be corrected. Settings of earlier versions SHALL stay valid.

#### Scenario: Last value too high
- **WHEN** the last value is 1 m³ or 0.1 m³ too high, and all or some of the right readings are unsure at the position in question
- **THEN** every reading is treated as with the correction off, and the wrong value is left or reported as soon

#### Scenario: Unsure but right readings
- **WHEN** the last value is right, and right readings are unsure at any position
- **THEN** the published values are the same as with the correction off

#### Scenario: Needle read from the wrong end
- **WHEN** the first dial surely stands at 3.2, and the second is unsure between 7.0 and 2.0
- **THEN** 2.0 is used, and Home says so

#### Scenario: Old settings
- **WHEN** the config contains `min_signal_agreement` and `rate_tolerance_factor`
- **THEN** it is valid, and they have no effect
