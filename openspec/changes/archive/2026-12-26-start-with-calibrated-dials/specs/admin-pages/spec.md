# Spec Delta

## ADDED Requirements

### Requirement: The setup leads to the calibration
In the calibrated mode, the page that ends the setup SHALL link to the calibration and say how long it takes and what can be wrong until then. The Calibration page SHALL ask for the dials to be drawn first if there are none. The Training page SHALL say that dial models are not in use while the dials are read by the needle.

#### Scenario: End of the first setup
- **WHEN** the setup of a new install is finished
- **THEN** the page links to the calibration

#### Scenario: Mode changed during the setup
- **WHEN** the user chooses the trained model in the Dials step
- **THEN** the end of the setup does not mention the calibration

### Requirement: A missing needle is reported in the setup
If the dials are read by the needle colour and hardly any of it is in a box, the ROI page SHALL name the dial and the ways out: check the box, set the colour, or use a trained model. The Calibration page SHALL advise against calibrating.

#### Scenario: Black needles
- **WHEN** a box is drawn around a dial with a black needle
- **THEN** the ROI page says that its value means nothing, although one is shown
