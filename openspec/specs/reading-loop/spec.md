# reading-loop Specification

## Purpose

Keeps the meter reading cycle running and its state consistent when the camera, the broker or the user interferes.

## Requirements

### Requirement: Reset wins over a running reading
A reset or manual value given during a reading SHALL take effect after that reading and MUST NOT be overwritten by it. This SHALL apply to the web UI and MQTT.

#### Scenario: Reset during a reading
- **WHEN** the owner resets the previous value while a reading is running
- **THEN** the previous value is empty afterwards and the next reading sets a new baseline

### Requirement: A reading has a time limit
A reading SHALL be given up after an overall limit, recorded as failed, and followed by the next scheduled reading.

#### Scenario: Camera sends data endlessly slowly
- **WHEN** the camera keeps the connection open and sends a few bytes at a time
- **THEN** the reading fails after the limit and the next one starts on schedule

### Requirement: Triggers do not pile up
While a reading is running, at most one further reading SHALL wait. Additional triggers SHALL be merged into it.

#### Scenario: Burst of triggers
- **WHEN** 20 triggers arrive during one reading
- **THEN** exactly one more reading follows

### Requirement: Trigger settings apply at once
A changed trigger mode or interval SHALL take effect when it is saved, without a restart. A running reading MUST NOT be cancelled by it.

#### Scenario: Shorter interval
- **WHEN** the owner shortens the interval while the service waits for the next reading
- **THEN** the next reading starts after the new interval, counted from the change

#### Scenario: Switching to cyclic readings
- **WHEN** the owner changes the mode from `mqtt` to `cyclic`
- **THEN** cyclic readings start without a restart

### Requirement: Rate history survives a restart
The recent readings used for plausibility and leak detection SHALL be restored after a restart. Entries that do not fit the stored value SHALL be ignored.

#### Scenario: Container restart
- **WHEN** the container restarts between two readings
- **THEN** the next reading is checked against the earlier consumption rate

#### Scenario: State from an older version
- **WHEN** the stored state has no rate history
- **THEN** the service starts with an empty history and keeps the previous value

### Requirement: Broker outages do not disturb readings
The service SHALL start without waiting for the broker, keep reading while it is unreachable, and reconnect by itself with a single connection attempt at a time.

#### Scenario: Broker offline at start
- **WHEN** the service starts while the broker is offline
- **THEN** the web UI is available and publishing begins once the broker is back

### Requirement: Limited uploads and temporary results
Oversized request bodies SHALL be refused with 413 before they are processed. Unconfirmed previews and scan results SHALL expire.

#### Scenario: Oversized image
- **WHEN** a client submits a training image above the limit
- **THEN** it is refused with 413 and nothing is stored

### Requirement: Uncertain readings wait for an answer during a broker outage
A reading that needs a confirmation SHALL stay pending while the broker is unreachable. The request SHALL be sent once after the reconnect if the reading still waits. The time limit SHALL count from the reading, and a reading without a valid answer by then SHALL be discarded.

#### Scenario: Broker returns in time
- **WHEN** a reading needs a confirmation while the broker is offline, and the broker returns within the time limit
- **THEN** the request is sent once and the answer decides about the reading

#### Scenario: Broker stays away
- **WHEN** the broker is still offline at the time limit
- **THEN** the reading is discarded, the earlier value counts, and later readings go on

#### Scenario: Answer that is not understood
- **WHEN** the answer is neither confirm, reject nor a correction with a valid number
- **THEN** the reading keeps waiting and the time limit keeps running

### Requirement: A restart never adopts an unconfirmed value
A value SHALL be stored as the previous value only after it was accepted without a question, confirmed, corrected or set by hand. After a restart the last such value SHALL count, and a reading that was still waiting SHALL be discarded.

#### Scenario: Restart while waiting
- **WHEN** 12.3000 is confirmed, 12.4010 waits for an answer and the service restarts
- **THEN** the previous value is 12.3000 and the next reading is checked against it

#### Scenario: Restart while the first value waits
- **WHEN** no value was ever confirmed and the service restarts while the first one waits
- **THEN** there is no previous value

#### Scenario: Restart after the answer
- **WHEN** the waiting value was confirmed or corrected and the service restarts
- **THEN** the confirmed or corrected value is the previous value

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
