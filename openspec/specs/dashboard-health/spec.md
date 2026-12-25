# dashboard-health Specification

## Purpose

Lets a dashboard user see at a glance whether the displayed reading is current and whether the server can be reached.

## Requirements

### Requirement: Health banner
The dashboard SHALL show the plain-language reason as the fault state of its single status line while the health result is a problem, and no fault otherwise.

#### Scenario: Rejected readings
- **WHEN** readings are rejected repeatedly
- **THEN** the status line says so and tells the user what to check

### Requirement: Age of the reading
The dashboard SHALL show how long ago the displayed value was accepted, calculated on the server.

#### Scenario: Wrong clock on the phone
- **WHEN** the phone's clock is wrong by an hour
- **THEN** the displayed age is still correct

### Requirement: Connection loss
Every page SHALL show a "connection lost" banner after several failed checks in a row and remove it when the server answers again. On the dashboard it SHALL replace the status line while it is shown. An expired session SHALL lead to the login page instead.

#### Scenario: Server restarts
- **WHEN** the server is down for a minute and returns
- **THEN** the banner appears and disappears without user action

#### Scenario: Short glitch
- **WHEN** a single check fails
- **THEN** no banner appears

#### Scenario: Connection lost on the dashboard
- **WHEN** the connection is lost while the dashboard shows an accepted reading
- **THEN** the page no longer calls the reading accepted, and the old value stays visible

### Requirement: Returning to a background tab
When a tab becomes visible again, it SHALL check the server immediately before it shows a problem.

#### Scenario: Phone wakes up
- **WHEN** the user returns to the tab after an hour
- **THEN** the current state appears without a false warning

### Requirement: New version
After an update, an open dashboard SHALL reload itself. Pages where unsaved work can be lost SHALL show a notice instead.

#### Scenario: Update while editing
- **WHEN** the server is updated while the config editor has unsaved changes
- **THEN** a notice offers to reload and the text is kept

### Requirement: One language
All text on the web UI SHALL be in English.

#### Scenario: Status display
- **WHEN** the dashboard shows the reading status
- **THEN** it contains no German text
