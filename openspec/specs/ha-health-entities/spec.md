# ha-health-entities Specification

## Purpose

Lets Home Assistant tell a trustworthy reading from a frozen one, and lets users build alerts on it without polling the app.

## Requirements

### Requirement: Entities become unavailable with the service
All entities of an instance, except its connection sensor, SHALL become unavailable when the service stops, crashes or loses the broker, and available again after a reconnect.

#### Scenario: Crash
- **WHEN** the service is killed
- **THEN** its entities become unavailable once the broker notices the lost connection

#### Scenario: Clean stop
- **WHEN** the container is stopped
- **THEN** its entities become unavailable immediately

#### Scenario: Publishing switched off
- **WHEN** the owner turns off Home Assistant publishing
- **THEN** the entities become unavailable instead of keeping the last value

### Requirement: Problem entity
The system SHALL provide a problem binary sensor that follows the health result and carries the reason and the time of the last good reading as attributes.

#### Scenario: Problem appears and clears
- **WHEN** the camera fails and later recovers
- **THEN** the sensor turns on with a reason and turns off after the next accepted reading

### Requirement: Last good reading entity
The system SHALL provide a timestamp sensor with the time of the last accepted reading, not of the last message.

#### Scenario: Rejected reading
- **WHEN** a reading is rejected
- **THEN** the timestamp does not change

### Requirement: Pipeline status entity
The system SHALL provide a sensor with the pipeline status and the last error as an attribute.

#### Scenario: Status without a new value
- **WHEN** the pipeline status changes and no reading is accepted
- **THEN** the sensor changes within about a minute

### Requirement: Result of the last reading
The sensors for the status and for the alignment failures in a row SHALL follow every reading, also if no value is accepted. Every status the service can have SHALL be one of the options of the status sensor.

#### Scenario: Camera out of place
- **WHEN** the images can no longer be aligned
- **THEN** the status sensor shows "alignment_failed" and the other sensor counts the failures, within about a minute

#### Scenario: Health message during a reading
- **WHEN** the health message is repeated while a reading runs
- **THEN** the status sensor keeps the result of the last reading

### Requirement: A hung service is noticed
The health message SHALL be repeated at least every minute, and the problem sensor SHALL expire if it is not repeated for 5 minutes.

#### Scenario: Process hangs
- **WHEN** the service keeps its connection but stops working
- **THEN** the problem sensor becomes unavailable within about 5 minutes

### Requirement: Published state makes no claim about the connection
The retained reading MUST NOT claim that the service is connected. The connection sensor SHALL follow the availability of the service.

#### Scenario: Service has died
- **WHEN** the service is dead and Home Assistant restarts
- **THEN** the connection sensor shows disconnected

### Requirement: Recovery notification
After a stale notification, the system SHALL send exactly one recovery notification when the pipeline is OK again.

#### Scenario: Camera returns
- **WHEN** a stale notification was sent and the next reading is accepted
- **THEN** one recovery notification is sent

### Requirement: Separate instances
Instances with their own MQTT client id, publish topic and device id SHALL NOT affect each other's entities. Existing installs SHALL keep their entities without a config change.

#### Scenario: Stopping a second instance
- **WHEN** a debug instance with its own client id, topic and device id is stopped
- **THEN** the entities of the production instance stay available

#### Scenario: Second instance with publishing switched off
- **WHEN** an instance that does not publish to Home Assistant is started and stopped with the default topics
- **THEN** the entities of the publishing instance stay available

#### Scenario: Update of an existing install
- **WHEN** an existing install is updated
- **THEN** its entities keep their ids and history

### Requirement: Model sensors name what read the value
The sensors for the digit and the dial model SHALL name what read the published value. While the dials are read by the needle, the dial sensor SHALL show the name of the method instead of a model. The ids, names and topics of both sensors SHALL stay.

#### Scenario: Calibrated dials
- **WHEN** a reading is accepted while the dials are read by the calibrated needle
- **THEN** the dial sensor shows "Calibrated needle", also if the config names a dial model

#### Scenario: Update of an existing install
- **WHEN** an install that reads the dials with a model is updated
- **THEN** both sensors show the same model names as before, under the same ids

#### Scenario: Switch to the trained model
- **WHEN** the user switches from the needle to the trained model and the next reading is accepted
- **THEN** the dial sensor shows the name of the model
