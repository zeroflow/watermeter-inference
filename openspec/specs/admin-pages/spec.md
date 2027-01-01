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
The field for the reading SHALL be prefilled like the one on Home until the user changes it. Setting the reading SHALL ask for confirmation with the old and the new value and state that the next reading is checked against the new one. Resetting it SHALL state which value is forgotten and that the next reading is accepted unchecked.

#### Scenario: Set the reading
- **WHEN** the reading is 12.3000 and the user enters 12,5
- **THEN** the confirmation names 12.3000 and 12.5000, and nothing changes if it is declined

#### Scenario: No accepted reading yet
- **WHEN** no reading was accepted yet
- **THEN** the confirmation says so instead of showing an old value

#### Scenario: Typed before the suggestion arrives
- **WHEN** the user has typed into the field before the page knows the value
- **THEN** the typed text stays

### Requirement: Start models are marked where they are chosen
The model list SHALL mark every start model that comes with the app as only meant for collecting images. The page that ends the setup SHALL name entering the value first, with a button that leads there. While a start model is active, it SHALL say that readings alone cannot give the value, and that own images and models come next. With own models, the text about three agreeing readings SHALL stay.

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

### Requirement: MQTT can be skipped in the setup
The MQTT step of the setup SHALL say that it is optional, SHALL offer to skip it, and SHALL say what that means. Skipping SHALL end the step. The step SHALL then say that MQTT was left out and how to set it up later. The offer SHALL NOT be shown once a broker is stored.

#### Scenario: Skip in the first setup
- **WHEN** the user skips the step after drawing the dials
- **THEN** the end of the setup appears and names entering the value as the next step

#### Scenario: Broker typed, then skipped
- **WHEN** the user has typed a broker and selects the skip button
- **THEN** the page asks before it drops the text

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

### Requirement: The setup offers the search first
After the camera is set, the setup SHALL open the search for regions. It SHALL offer the steps by hand as the other way, and these SHALL work without the search. On an install that is set up, the search SHALL be available and SHALL NOT open by itself.

#### Scenario: Camera saved in the setup
- **WHEN** the camera was saved in the first setup
- **THEN** the step "Find regions" opens

#### Scenario: By hand
- **WHEN** the owner selects "Set up by hand"
- **THEN** the step "Lens and rotation" opens, and the steps follow as before

#### Scenario: Everything found and saved
- **WHEN** correction, markers, digits and dials were saved by the search
- **THEN** the setup goes on with MQTT

#### Scenario: Update of an install
- **WHEN** an install with saved regions is updated and the owner opens the ROI page
- **THEN** no step opens by itself
