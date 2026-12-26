# Spec Delta

## ADDED Requirements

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
