# Spec Delta

## MODIFIED Requirements

### Requirement: Health banner
The dashboard SHALL show the plain-language reason as the fault state of its single status line while the health result is a problem, and no fault otherwise.

#### Scenario: Rejected readings
- **WHEN** readings are rejected repeatedly
- **THEN** the status line says so and tells the user what to check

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
