# admin-pages Specification

## Purpose

Defines the structure and behaviour of the pages used to set up and maintain the reader: Training, ROI, Calibration and Config.

## Requirements

### Requirement: Comparable class counts
The Training page SHALL show the images per digit and per dial value as bars that start at zero, with the count at the end. NAN SHALL be listed outside the digit scale.

#### Scenario: Many NAN images
- **WHEN** NAN has four times as many images as any digit
- **THEN** the digit bars use the full width and the NAN count is given separately

### Requirement: Small classes are marked
A class with fewer images than a fixed minimum SHALL be marked, and the page SHALL state that minimum.

#### Scenario: Small class
- **WHEN** the digit 7 has fewer images than the minimum
- **THEN** its row is marked and the page names the minimum

### Requirement: Introduction only without data
The Training page SHALL show the introduction only while there is no training data. Uploading, generating and importing data SHALL stay reachable afterwards.

#### Scenario: Data exists
- **WHEN** labelled images exist
- **THEN** the introduction is hidden and a ZIP file can still be uploaded

### Requirement: Training state beside its action
The Training page SHALL show the state of the training in one status line next to the start button.

#### Scenario: Idle
- **WHEN** no training is running
- **THEN** the line beside the start button says so

### Requirement: The camera image leads the ROI page
The ROI page SHALL show the camera image as its main content and the steps as a list. Only the active step and its regions SHALL be highlighted. Region outlines and names SHALL be legible on light and dark parts of the image.

#### Scenario: All steps finished
- **WHEN** all steps are complete and none is being edited
- **THEN** no step is highlighted and each shows its result

#### Scenario: Region not read yet
- **WHEN** a region has no recognised value
- **THEN** the page says "Not read yet" instead of a question mark

### Requirement: Age of the reference image
The ROI page SHALL show when the reference image was taken.

#### Scenario: Old reference image
- **WHEN** the reference image is three weeks old
- **THEN** the page shows its date and age

### Requirement: Calibration shows angles side by side
The Calibration page SHALL show each dial large, with its measured and corrected values side by side, and one main action for the current step.

#### Scenario: Calibrated dial
- **WHEN** a dial is calibrated
- **THEN** its raw and corrected values can be compared without opening another view

### Requirement: Order of the Config page
The Config page SHALL show settings first, then the configuration file, and corrections of the reading last. Saving SHALL be possible only when something was changed.

#### Scenario: No changes
- **WHEN** the configuration file is loaded and not edited
- **THEN** the save button is disabled and looks quieter than the active buttons

### Requirement: Corrections are confirmed with both values
Setting the reading SHALL ask for confirmation with the old and the new value and state that the next reading is checked against the new one. Resetting it SHALL state which value is forgotten and that the next reading is accepted unchecked.

#### Scenario: Set the reading
- **WHEN** the reading is 12.3000 and the user enters 12,5
- **THEN** the confirmation names 12.3000 and 12.5000, and nothing changes if it is declined

#### Scenario: No accepted reading yet
- **WHEN** no reading was accepted yet
- **THEN** the confirmation says so instead of showing an old value

### Requirement: Start models are marked where they are chosen
The model list SHALL mark every start model that comes with the app as only meant for collecting images. The page that ends the setup SHALL say, while a start model is active, that the value has to be entered by hand and that own images and models come next. With own models, the text about three agreeing readings SHALL stay.

#### Scenario: Model list
- **WHEN** the Training page lists a start model and a trained model
- **THEN** only the start model is marked, whether it is active or not

#### Scenario: End of the first setup
- **WHEN** the setup is finished with the start models
- **THEN** the page says that the value has to be entered, and why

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
