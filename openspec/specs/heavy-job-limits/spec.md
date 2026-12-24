# heavy-job-limits Specification

## Purpose

Keeps compute-heavy actions from starving the reading loop, and tells the user why an action was not started.

## Requirements

### Requirement: One run at a time
Synthetic generation, a manual reading and a mislabel scan SHALL each refuse a second run with 409 while one is in progress.

#### Scenario: Second mislabel scan
- **WHEN** a mislabel scan is running and another is started
- **THEN** the second is refused with 409 and the first continues

### Requirement: Limited training queue
Training jobs started while one is running SHALL be queued up to a limit of 200 waiting jobs. Further jobs SHALL be refused with 409.

#### Scenario: Queue full
- **WHEN** 200 jobs are waiting and another is started
- **THEN** it is refused with 409 and the queue is unchanged

### Requirement: Rapid repeats are slowed down
Repeated starts of the same heavy action SHALL be limited with 429 and a retry time. For training this applies only to a start that would run at once; a start while another job runs or waits is queued instead. Scheduled and MQTT-triggered readings SHALL NOT be affected.

#### Scenario: Script in a loop
- **WHEN** a client starts manual readings in a tight loop
- **THEN** it receives 429 with a retry time and cyclic readings continue on schedule

#### Scenario: Matrix training
- **WHEN** several training jobs are started back to back
- **THEN** the first runs, the others are queued and none is answered with 429

### Requirement: Refusals are visible in the UI
The UI SHALL show a plain message for every refused action.

#### Scenario: Button pressed twice
- **WHEN** the user presses Read Now during a reading
- **THEN** the page says that a reading is already running

### Requirement: Scans do not block the app
While a mislabel scan runs, the dashboard and the reading loop SHALL keep responding.

#### Scenario: Scan of a large dataset
- **WHEN** a scan runs over several thousand images
- **THEN** the health endpoint keeps answering within one second
