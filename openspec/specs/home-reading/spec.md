# home-reading Specification

## Purpose

Defines how Home presents the meter reading, the evidence behind each digit, and the one state the reading is in.

## Requirements

### Requirement: The register shows the accepted reading
Home SHALL show the last accepted reading as one roller per digit and dial, for any configured number of them. Decimal places SHALL be distinguishable from whole cubic metres. A rejected reading SHALL NOT replace it.

#### Scenario: Reading rejected
- **WHEN** 12.3000 was accepted and a new reading of 15.9000 is rejected
- **THEN** the rollers still show 12.3000

#### Scenario: Reading of zero
- **WHEN** the accepted reading is 0
- **THEN** the register shows zeros instead of a "no data" message

### Requirement: Evidence below each digit
Below each roller, Home SHALL show the camera crop and the raw value of the latest reading for that position, and its place value. The confidence SHALL be shown only when it is below the configured threshold.

#### Scenario: Raw value differs from the roller
- **WHEN** a dial reads 1.44 and the roller shows 1
- **THEN** the raw value 1.44 is visible below the crop

#### Scenario: No image yet
- **WHEN** the service was restarted and has not read yet
- **THEN** the rollers show the stored reading and the crop areas say that there is no image yet

### Requirement: Enlarged crop
Selecting a crop SHALL show it enlarged and offer to send it to labelling.

#### Scenario: Send to labelling
- **WHEN** the user opens a crop and chooses to send it to labelling
- **THEN** the image appears among the unlabelled images and the page confirms it

### Requirement: Exactly one status
Home SHALL show exactly one state: fault, check, reading in progress or accepted. The first that applies in this order SHALL win. Further findings SHALL be listed below the leading one, not as another status. A note that needs no action is not a finding: it SHALL NOT turn "accepted" into "check", but SHALL stay readable.

#### Scenario: Accepted with a finding
- **WHEN** a reading is accepted although two dials do not match
- **THEN** one status "check" appears, and no "OK" next to it

#### Scenario: Note without action
- **WHEN** a reading is accepted and only a small step back was ignored
- **THEN** the status is "accepted" and says that the step back was ignored

#### Scenario: Two findings
- **WHEN** MQTT is disconnected and a dial needs a look
- **THEN** one status is shown and both findings can be read in it

#### Scenario: Health problem while reading
- **WHEN** a new reading starts while the health result is a problem
- **THEN** the fault stays visible

### Requirement: Findings are explained
Each finding SHALL say what is unusual, whether the shown value counts and what the user can do. Findings about a position SHALL name it with the read value and, if known, the expected one. If readings are refused because they do not fit the last value, the advice SHALL cover the case that the image is clear and the recognition misreads it: send the image to labelling, train a model and activate it. Entering the value SHALL only be the main action when it can end the refusal.

#### Scenario: Dials do not match
- **WHEN** A1 reads 1.44 and A2 reads 8.25
- **THEN** the status names both values and the value A1 should be near

#### Scenario: Rejected reading
- **WHEN** a reading is rejected
- **THEN** the status names the rejected value, the reason and the value that is kept

#### Scenario: Unknown finding
- **WHEN** a warning has no prepared explanation
- **THEN** its original text is shown instead of being dropped

#### Scenario: Clear digit misread after the value was entered
- **WHEN** the owner has entered 33.333 and D4, which shows a clear 3, is still read as 8
- **THEN** the status says that the recognition misreads the digit if its image is clear, names labelling and training, and does not say that entering the value ends it

#### Scenario: Digit between two values
- **WHEN** the last digit is turning and two values are possible after a gap
- **THEN** the status names both and says that it ends when the digit is clear or when the value is entered

### Requirement: One marked position
At most one position in the register SHALL be marked: the one the leading finding is about.

#### Scenario: Leading finding without a position
- **WHEN** the leading finding is that MQTT is disconnected
- **THEN** no position is marked

### Requirement: Home stays current
Home SHALL refresh by itself at a configurable interval of 2 to 60 seconds, by default 5. It SHALL NOT be possible to turn the refresh off.

#### Scenario: Existing configuration
- **WHEN** an install has no interval configured or an unusable value
- **THEN** Home refreshes every 5 seconds

#### Scenario: Reading in progress
- **WHEN** a new reading is running
- **THEN** the register stays visible

### Requirement: Readable by screen readers
The register SHALL be announced as one value with its unit. A changed status SHALL be announced once, and an unchanged one not again.

#### Scenario: Refresh without a change
- **WHEN** Home refreshes ten times with the same state
- **THEN** a screen reader announces nothing

### Requirement: Heading names the meter
Home SHALL use the configured device name as its heading and show when the reading was accepted.

#### Scenario: Named meter
- **WHEN** the device name is "Garden meter"
- **THEN** the heading of Home is "Garden meter"

### Requirement: Active start models are named
While positions are read by a start model that comes with the app, Home SHALL show a note that names what it reads, says that it is only meant for collecting images, and links to the next steps. The note SHALL NOT be a status or a finding: it SHALL change neither the one status, nor the health result, nor anything sent to Home Assistant. A dial model that is not in use because the dials are read another way SHALL NOT be named.

#### Scenario: Accepted reading with a start model
- **WHEN** a reading is accepted while a start model is active
- **THEN** the status is "accepted", and the note stands beside it

#### Scenario: Next steps
- **WHEN** the note is shown
- **THEN** it names labelling, training and activating, and entering the value only if there is none

#### Scenario: Own models
- **WHEN** both models in use were trained by the owner
- **THEN** there is no note

#### Scenario: Same name, other model
- **WHEN** the active model has the name of a start model but other weights
- **THEN** there is no note

#### Scenario: Existing install
- **WHEN** a start model was copied to the models folder by an earlier version, or renamed there
- **THEN** it is recognised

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

### Requirement: The way out stands beside the status
If the leading finding needs an action that the app offers, the status SHALL show its button beside one sentence that says what is wrong. The page SHALL have at most one main action. The button SHALL be visible without scrolling at 1280 x 800 and 360 x 740 pixels.

#### Scenario: Wrong stored value
- **WHEN** the camera reads 56.2000, 57.2000 is stored and the reading is rejected
- **THEN** the status starts with both values, and the main button beside it opens the correction

#### Scenario: Setup not finished
- **WHEN** no regions are drawn yet
- **THEN** the button leads to the setup, not to the value

### Requirement: The value is entered on Home
Without a value, or after a rejected reading, Home SHALL offer to enter the value. The dialog SHALL show the images of the last reading with the recognised values and SHALL ask to compare every digit. The field SHALL start with the last complete reading if it was rejected, otherwise with the stored value, otherwise empty.

#### Scenario: Start model with a wrong digit
- **WHEN** a start model reads 171.2340 on a meter at 71.2340
- **THEN** the field contains 171.2340, the dialog asks to compare every digit, warns about the start model, and changes nothing before it is saved

#### Scenario: No complete reading
- **WHEN** the last image gave no complete reading and 12.3000 is stored
- **THEN** the field contains 12.3000

### Requirement: Saving in the dialog sets the value
The dialog SHALL name the stored value, and SHALL warn beside the field while a start model is active. Saving SHALL set the value without a further question. Point and comma SHALL both count as decimal separator.

#### Scenario: Value saved
- **WHEN** the owner types 71,2340 and saves
- **THEN** it counts at once, and Home says that it was set by hand

### Requirement: A refresh does not disturb the owner
A refresh of Home SHALL change neither typed text, the focus, an open dialog, opened details nor the scroll position. A newer reading SHALL NOT change the content of an open dialog.

#### Scenario: Slow typing
- **WHEN** the owner types the value while Home refreshes several times and a new reading arrives
- **THEN** the text and the focus stay

### Requirement: Nothing is said twice
The status SHALL use words for the owner, not those of the log. A rejection SHALL be reported once, and the same advice SHALL be given once. While no reading counts, findings about single positions SHALL be listed as details that can be opened, without advice of their own.

#### Scenario: One rejection, one report
- **WHEN** the last 206 readings were rejected for the same reason and the health result is a problem because of that
- **THEN** the status names the rejection once, with the number of readings, and lists no second entry about it

#### Scenario: No value yet
- **WHEN** there is no value, two dials do not match and two digits are uncertain
- **THEN** the status asks for the value, and the four findings are in the details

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

### Requirement: The reason for an outdated calibration is named
If the dials are read without their calibration because the camera was moved, the picture has shifted, rotation or lens were changed, or the owner has not yet answered, Home SHALL name this reason in the note about the dials and lead to the Calibration page. The status and the published health SHALL be the same as for dials that were never calibrated.

#### Scenario: Camera moved
- **WHEN** the calibration is outdated because the camera was moved
- **THEN** the note says that the camera was moved and that new images are needed, not that the dials were never calibrated

#### Scenario: Question open
- **WHEN** the owner has not answered whether the camera was moved
- **THEN** the note asks for the answer

#### Scenario: New collection is running
- **WHEN** images are being collected after the move
- **THEN** the note says so and leads to the progress

#### Scenario: Calibrated again
- **WHEN** the dials were calibrated for the present picture
- **THEN** the note is gone

### Requirement: Regions to check are named
While regions have to be checked after a changed correction of the picture, Home SHALL show a note that says so and links to the ROI page. The note SHALL change neither the status, nor the health result, nor a reading, nor anything sent to Home Assistant.

#### Scenario: Correction saved, regions not checked
- **WHEN** a correction was saved, the regions could not be moved along, and the owner leaves the page
- **THEN** Home says that the boxes may not fit the image and links to the ROI page

#### Scenario: All regions saved again
- **WHEN** the owner has saved the last of these regions
- **THEN** the note disappears

#### Scenario: Regions moved along
- **WHEN** a correction was saved and the regions were moved along with the picture
- **THEN** there is no such note
