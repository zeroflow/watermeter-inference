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
