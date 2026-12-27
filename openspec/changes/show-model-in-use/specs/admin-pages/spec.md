# Spec Delta

## ADDED Requirements

### Requirement: The Training page names what reads
The Training page SHALL say what reads the digits and what reads the dials: the active model, or the method with its name from the ROI page. A model that is chosen in the config but does not read SHALL be marked as selected and not in use, with the reason if it cannot be used.

#### Scenario: Calibrated dials
- **WHEN** the dials are read by the calibrated needle and the config names a dial model
- **THEN** the page names the calibrated needle for the dials, and the row of the dial model says that it is selected and not in use

#### Scenario: Refused digit model
- **WHEN** the digit model in the config is refused
- **THEN** the page says that no model reads the digits and why, and the model can be activated again after it was repaired

### Requirement: Selecting a dial model while the needles are read
While the dials are read by the needle, the button on a dial model SHALL say *Select* instead of *Activate*. After it, the page SHALL say that the needles are still read and where to switch to the trained model.

#### Scenario: Select, then switch
- **WHEN** the user selects a dial model and then chooses "Trained model" on the ROI page
- **THEN** this model reads the dials and is shown as active

### Requirement: The selected model cannot be deleted on the page
The Training page SHALL NOT offer to delete a model that is active or selected in the config.

#### Scenario: Unused dial model
- **WHEN** the dials are read by the needle
- **THEN** the selected dial model cannot be deleted, and every other dial model can
