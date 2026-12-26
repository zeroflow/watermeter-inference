# Spec Delta

## ADDED Requirements

### Requirement: Dials that are not calibrated are named
In the calibrated mode, Home SHALL show a note while a dial has no calibration that fits its box. The note SHALL say how far the value can be off, whether the calibration was not started, is collecting, is running or has failed, and link to it. If hardly any needle colour was found in a dial, the note SHALL say that instead and link to the ROI page. The note SHALL change neither the status, nor the health result, nor a reading, nor anything sent to Home Assistant.

#### Scenario: New install
- **WHEN** a reading is accepted and no dial is calibrated
- **THEN** the status is the same as without the note, and the note links to the Calibration page

#### Scenario: Box moved after the calibration
- **WHEN** the box of the second dial was moved
- **THEN** the note names A2 only

#### Scenario: Black needles
- **WHEN** the needles are black and a little red print is read instead
- **THEN** the note names the dials and says that their values can be completely wrong

#### Scenario: Other modes
- **WHEN** the dials are read by a model or by the needle colour only, or the meter has no dials
- **THEN** there is no note
