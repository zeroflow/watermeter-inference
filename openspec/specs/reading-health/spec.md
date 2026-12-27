# reading-health Specification

## Purpose

Defines once, for all outputs, whether the displayed meter reading can be trusted, so that Home Assistant and the dashboard never disagree.

## Requirements

### Requirement: One health result
The system SHALL derive a single health result with a problem flag, a reason code, a plain-language reason and the time of the last accepted reading. Home Assistant, the dashboard and the status API SHALL use this result.

#### Scenario: Same answer everywhere
- **WHEN** the pipeline fails
- **THEN** Home Assistant and the dashboard report a problem with the same reason

### Requirement: Failed pipeline is a problem
The health result SHALL be a problem while the pipeline status is FAILED or STALE.

#### Scenario: Camera unreachable
- **WHEN** the camera cannot be reached
- **THEN** the health result is a problem that names the camera

### Requirement: Endless rejections are a problem
The health result SHALL be a problem when a configurable number of consecutive readings was rejected, even if images and recognition work.

#### Scenario: Every reading rejected
- **WHEN** 10 readings in a row are rejected with the default setting
- **THEN** the health result is a problem that names the rejection reason

### Requirement: An old reading is a problem
The health result SHALL be a problem when the last accepted reading is older than a configurable limit. Without a setting, the limit SHALL be three reading intervals but at least 30 minutes with cyclic readings, and 12 hours when readings are only triggered by MQTT. While a doubtful step waits for agreeing readings, the time SHALL count from the first waiting reading since the last accepted value.

#### Scenario: No trigger arrives
- **WHEN** no reading was triggered for longer than the limit
- **THEN** the health result becomes a problem without any new reading

#### Scenario: Unchanged meter value
- **WHEN** no water is used and readings are accepted with the same value
- **THEN** the health result is not a problem

#### Scenario: Doubtful step with rare readings
- **WHEN** readings come every 15 minutes and a doubtful step is accepted with the third one
- **THEN** the health result is not a problem at any time

#### Scenario: Step that never gets accepted
- **WHEN** steps keep waiting because the readings never agree
- **THEN** the health result becomes a problem when the limit has passed since the first of them

### Requirement: Start-up grace period
After a start, the age of the last reading SHALL NOT raise a problem until a first reading could reasonably have completed. Other failures SHALL be reported immediately.

#### Scenario: Restart after a long downtime
- **WHEN** the service starts with a last reading from two days ago
- **THEN** no age problem is reported during the grace period, and one is reported afterwards if no reading was accepted

### Requirement: Unfinished setup is named
If no models, detection regions or camera are configured, the reason SHALL say that setup is incomplete.

#### Scenario: Fresh install
- **WHEN** no detection regions are configured
- **THEN** the reason says that setup is not finished

### Requirement: A repeated camera image is a problem
The health result SHALL be a problem when readings have received exactly the same image data over a longer time than the age limit for readings. The reason SHALL name the camera, how long the image has not changed, and the setting for cameras that take pictures less often. The problem SHALL end with the first reading of a different image.

#### Scenario: Camera stopped taking pictures
- **WHEN** readings every 5 minutes get the same image for more than 30 minutes and are accepted
- **THEN** the health result is a problem that names the camera, on Home and in Home Assistant

#### Scenario: Camera takes pictures less often than the readings
- **WHEN** readings run every minute and the camera takes a new picture every 5 minutes
- **THEN** the health result is not a problem

#### Scenario: Readings are rare
- **WHEN** two readings a day get different images
- **THEN** the health result is not a problem because of the images

#### Scenario: Camera works again
- **WHEN** the problem is shown and the next reading gets a different image and is accepted
- **THEN** the health result is not a problem

### Requirement: A value that is not stored is a problem
If the accepted value, a value set by hand or a reset cannot be stored, the health result SHALL be a problem that names the cause and says that a restart brings back an older value. It SHALL end when the value has been stored. The reading itself SHALL still be published. A data directory that cannot be created SHALL be the same problem and SHALL NOT end the start.

#### Scenario: Disk full
- **WHEN** a reading is accepted while the data directory is full
- **THEN** the value is published, and the health result is a problem that names the full disk

#### Scenario: Rollover on a full disk
- **WHEN** the meter rolls over while the value cannot be stored, space is freed and the service restarts after the next reading
- **THEN** Home Assistant gets no second new meter cycle

#### Scenario: Space again
- **WHEN** space is freed and the next reading ends, accepted or not
- **THEN** the last accepted value is stored and the problem ends

#### Scenario: Restart on a full disk
- **WHEN** the service restarts while the disk is still full, and no reading is accepted
- **THEN** the older value is shown with the problem on

#### Scenario: Lost value and full disk
- **WHEN** the stored value was lost, the owner enters the value and it cannot be stored
- **THEN** the problem names the full disk, and after a restart it is the lost value again

### Requirement: Clock changes do not hide an old reading
While the service runs, the age of a reading, of a camera image and of the service itself SHALL NOT depend on the clock of the host. The clock SHALL only be used for a reading from before the start.

#### Scenario: Clock was ahead at the start
- **WHEN** the service starts with a clock two days ahead, a reading is accepted, the clock is corrected and no trigger arrives any more
- **THEN** the age problem is reported after the usual limit

#### Scenario: Clock was ahead when the value was stored
- **WHEN** the service starts with a stored reading whose time lies in the future
- **THEN** its age counts as unknown: the age problem counts from the start, and a new value is judged like one after a gap of one day

#### Scenario: Clock reaches the stored time
- **WHEN** no reading was accepted since such a start, the age problem is on, and the clock passes the stored time
- **THEN** the problem stays on

#### Scenario: Clock is set back during operation
- **WHEN** the clock is set back two hours between two readings
- **THEN** the time between them is still known, and catching up after a jump of the value is not blocked

#### Scenario: Clock jumps forward
- **WHEN** the clock jumps three days forward a minute after an accepted reading
- **THEN** no age problem is reported

### Requirement: A refused model is a problem
If an active model exists but cannot be used, the health result SHALL be a problem at once, with the reason `model_refused`, the name of the model and the cause, without a path. The last accepted value SHALL stay. The problem SHALL end when a model that can be used is loaded.

#### Scenario: Class list does not fit
- **WHEN** the active digit model has 11 outputs and the config lists 10 classes
- **THEN** the problem sensor is on, and the message names the model and both numbers

#### Scenario: New install without models
- **WHEN** the file of the model does not exist
- **THEN** the health result says that the setup is not finished, as before

### Requirement: The setup is no wait for a reading
Without an accepted reading, the time until an old reading is a problem SHALL count from the moment when readings became possible: the start, the end of the setup, or the switch to readings at a fixed interval, whichever came last.

#### Scenario: Long setup
- **WHEN** the setup takes 36 minutes and readings run every 5 minutes afterwards
- **THEN** no old reading is reported before 30 minutes have passed since the end of the setup

#### Scenario: Setting saved while waiting
- **WHEN** another setting is saved while no reading was accepted yet
- **THEN** the time goes on and does not start again

### Requirement: Dials that keep contradicting each other are a problem
In the calibrated mode, the health result SHALL be a problem with the reason `dials_contradict` when a calibrated dial has contradicted the next faster one by 0.35 or more in 10 readings in a row. The problem SHALL end after 10 readings in a row below this limit or with a new calibration. Readings SHALL still be accepted and published.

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
