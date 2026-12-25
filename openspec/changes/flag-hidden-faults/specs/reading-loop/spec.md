# Spec Delta

## ADDED Requirements

### Requirement: Alignment never switches itself off
If alignment is configured and cannot run, the reading SHALL fail before the recognition, and the health result SHALL say what is missing and how to repair it. Alignment counts as configured with `alignment.method: features`, or with at least two markers. A usable second method SHALL be used instead of failing. Without configured alignment, readings SHALL work as before.

#### Scenario: Reference image lost
- **WHEN** the method is `features`, no markers exist and the reference image is missing
- **THEN** no value is published, and the health result asks for a new reference image and a check of the regions

#### Scenario: Reference image damaged
- **WHEN** the reference image is only partly there or has too little detail
- **THEN** the reading fails with a reason that says so

#### Scenario: Markers as second method
- **WHEN** the reference image is missing and two markers with their images exist
- **THEN** the markers are used and the reading goes on

#### Scenario: Fresh install
- **WHEN** no digit regions are configured yet
- **THEN** the reason says that setup is not finished, as before

#### Scenario: Alignment never configured
- **WHEN** the config has no alignment method and no markers
- **THEN** readings are accepted without alignment, as before

### Requirement: A repeated image confirms nothing
A reading of exactly the same image data as before SHALL NOT count as a further agreeing reading for a doubtful step, a first value or a moved baseline. It SHALL NOT count as a further rejection, and SHALL NOT change the time from which the flow is calculated. The first reading of an image after a reset or a manual value SHALL count.

#### Scenario: First value from one picture
- **WHEN** no value was accepted yet and the camera sends the same clear picture ten times
- **THEN** nothing is accepted

#### Scenario: Slow camera
- **WHEN** no value was accepted yet, readings run every minute and the camera takes a new, agreeing picture every 5 minutes
- **THEN** the third picture is accepted, and no repeated rejection is reported before

#### Scenario: Flow with a slow camera
- **WHEN** the same camera shows 0.0300 more in the next picture
- **THEN** the flow is calculated over 5 minutes, and the value is accepted at once

### Requirement: Only a complete image becomes the reference
A new reference image SHALL replace the old one only if the camera sent a complete image and it could be stored.

#### Scenario: Camera sends an error page
- **WHEN** the owner fetches a new reference image and the camera answers with text or half an image
- **THEN** the page shows the reason and the old reference image stays

### Requirement: Setting the value reports a storage error
Setting or resetting the value by hand SHALL NOT be answered as successful if the result could not be stored. The answer SHALL say that the change is used now and lost at a restart.

#### Scenario: Manual value on a full disk
- **WHEN** the owner sets the value while the data directory is full
- **THEN** the page shows an error with the cause, and the health result is a problem

#### Scenario: Reset on a read-only directory
- **WHEN** the owner resets the value and the stored value cannot be removed
- **THEN** the page shows an error with the cause

### Requirement: Statistics cannot stop the service
A damaged statistics file SHALL NOT keep the service from starting or a reading from finishing. The file SHALL be kept under another name, and the statistics SHALL start again.

#### Scenario: Damaged file at the start
- **WHEN** the metrics or the collection counters contain invalid text or another structure
- **THEN** the service starts, readings run, and the damaged file is still there under another name

### Requirement: Training images cannot stop readings
An error while saving a training image SHALL NOT change the result of the reading. It SHALL be logged once until saving works again, and MUST NOT leave an incomplete image behind.

#### Scenario: Training directory full
- **WHEN** a reading has a position with low confidence and the training directory is full or read-only
- **THEN** the reading is accepted and published as usual, and no empty image is left

### Requirement: The recognition has a time limit
Recognition SHALL NOT block the web UI or the health messages. If recognizing one position takes longer than two minutes, the reading SHALL fail, and the health result SHALL be a problem that says that the recognition hangs.

#### Scenario: Recognition hangs
- **WHEN** a recognition call does not return
- **THEN** Home Assistant gets a problem with the reason within three minutes

#### Scenario: Normal recognition
- **WHEN** a reading runs
- **THEN** pages answer during the recognition, and the result is the same as before
