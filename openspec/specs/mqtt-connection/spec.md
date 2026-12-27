# mqtt-connection Specification

## Purpose

What the test of the MQTT connection proves, and how the app explains a connection to the broker that does not work.

## Requirements

### Requirement: The test proves the login
The connection test SHALL report success only after the broker has accepted the login. It SHALL end within a time limit, and the web UI, the readings and the running connection SHALL go on meanwhile. A failure SHALL say in plain words whether the login was refused, a login is missing, something other than an MQTT broker answers, or no answer came.

#### Scenario: Wrong password
- **WHEN** the password is wrong
- **THEN** the test fails and says that the broker refused the login, and to check user name and password

#### Scenario: Missing login
- **WHEN** the broker needs a login and none is entered
- **THEN** the test fails and says that a user name and password are needed

#### Scenario: Web server on the port
- **WHEN** a web server answers at this address and port
- **THEN** the test fails and says that this is not an MQTT broker

#### Scenario: No answer
- **WHEN** the connection opens but nothing answers the login
- **THEN** the test fails after the time limit

#### Scenario: Right login
- **WHEN** the broker accepts the login
- **THEN** the test reports success

### Requirement: The reason of a failed connection is shown
While the service is not connected to its broker, Home and the MQTT step SHALL show why the last attempt failed. The reason SHALL disappear with the next successful connection. It SHALL never contain a user name, a password or the address with a login in it.

#### Scenario: Wrong password saved
- **WHEN** a wrong password is saved
- **THEN** the MQTT step and the MQTT finding on Home say that the broker refused the login

#### Scenario: Corrected password
- **WHEN** the right password is saved afterwards
- **THEN** the reason is gone in both places

#### Scenario: Broker switched off
- **WHEN** the broker stops while the service runs
- **THEN** the reason says that the connection was lost or that the broker does not answer, not that the login was refused

### Requirement: The app works without a broker
If MQTT was skipped, readings SHALL start by themselves at the stored interval, nothing SHALL be sent to Home Assistant, and neither Home nor the health result SHALL report the missing broker. Existing settings SHALL stay as they are unless the user skips the step.

#### Scenario: Skipped
- **WHEN** the MQTT step was skipped with a stored interval of 300 seconds
- **THEN** a reading starts every 300 seconds, and Home reports no problem about MQTT

#### Scenario: Existing install
- **WHEN** an install with a broker is updated
- **THEN** its trigger, broker and publishing are unchanged
