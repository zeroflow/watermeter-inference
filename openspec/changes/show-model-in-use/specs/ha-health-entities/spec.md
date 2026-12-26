# Spec Delta

## ADDED Requirements

### Requirement: Model sensors name what read the value
The sensors for the digit and the dial model SHALL name what read the published value. While the dials are read by the needle, the dial sensor SHALL show the name of the method instead of a model. The ids, names and topics of both sensors SHALL stay.

#### Scenario: Calibrated dials
- **WHEN** a reading is accepted while the dials are read by the calibrated needle
- **THEN** the dial sensor shows "Calibrated needle", also if the config names a dial model

#### Scenario: Update of an existing install
- **WHEN** an install that reads the dials with a model is updated
- **THEN** both sensors show the same model names as before, under the same ids

#### Scenario: Switch to the trained model
- **WHEN** the user switches from the needle to the trained model and the next reading is accepted
- **THEN** the dial sensor shows the name of the model
