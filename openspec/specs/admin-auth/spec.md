# admin-auth Specification

## Purpose

Protects the whole web UI and API with one admin password, so that nobody on the network can read secrets or change the meter without logging in, while the owner can always recover access from the host.

## Requirements

### Requirement: First visit sets the admin password
While no admin password exists, the system SHALL send every page to a setup page that asks for a password of at least 8 characters and its confirmation. Only the setup page, static files and the health endpoint SHALL answer until then.

#### Scenario: Fresh or upgraded install
- **WHEN** a browser opens any page and no password exists
- **THEN** it is redirected to the setup page

#### Scenario: Invalid password
- **WHEN** the owner submits a password that is too short or does not match its confirmation
- **THEN** the setup page shows the reason and no password is stored

### Requirement: Setup closes permanently
Once a password exists, the system SHALL refuse every further setup attempt, including attempts submitted at the same time.

#### Scenario: Concurrent setup
- **WHEN** ten setup forms are submitted at the same time
- **THEN** exactly one sets the password and receives a session

### Requirement: Password seed from the environment
The operator SHALL be able to supply the first password through an environment variable or a secret file. The seed SHALL be used only while no password exists and MUST NOT appear in the log.

#### Scenario: Seed on first start
- **WHEN** the container starts with a valid seed and no password exists
- **THEN** the seed becomes the admin password and the setup page is closed

#### Scenario: Seed after setup
- **WHEN** the container starts with a seed and a password already exists
- **THEN** the stored password stays valid and the seed is ignored

### Requirement: A failed seed keeps setup closed
If a seed was supplied but could not be applied, the system MUST NOT offer the setup page. The web UI SHALL answer 503 and point to the container log, which SHALL state the reason without the seed value.

#### Scenario: Seed too short
- **WHEN** the container starts with a 5-character seed and no password exists
- **THEN** the setup page answers 503 and anonymous visitors cannot set a password

#### Scenario: Unreadable secret file
- **WHEN** the configured secret file cannot be read
- **THEN** the setup page answers 503 while readings and MQTT publishing continue

#### Scenario: Recovery from a failed seed
- **WHEN** the operator sets a password with the recovery command
- **THEN** login works without a restart

### Requirement: Optional setup token
The operator SHALL be able to require a one-time token on the setup page. The token SHALL be printed only in the container log.

#### Scenario: Wrong token
- **WHEN** the token is required and a visitor submits a wrong one
- **THEN** no password is stored and the attempt counts towards the throttle

### Requirement: Password creation reports storage problems
The system SHALL create the password on any writable data directory, including filesystems without hard links. If it cannot be stored, the setup page SHALL show a reason.

#### Scenario: No hard link support
- **WHEN** the data directory is on a filesystem that rejects hard links
- **THEN** setup succeeds and still accepts only one winner

#### Scenario: Read-only data directory
- **WHEN** the data directory is not writable
- **THEN** the setup page says the password could not be saved and why

### Requirement: Persistent login
A login SHALL last 30 days, renew while it is used, and survive browser and container restarts.

#### Scenario: Container restart
- **WHEN** the container restarts and its data directory is kept
- **THEN** a logged-in browser stays logged in

### Requirement: Logout
The owner SHALL be able to log out on the Account page, which SHALL be linked from every page. The UI SHALL state that changing the password is the way to end sessions on other devices.

#### Scenario: Logout
- **WHEN** the owner presses Logout
- **THEN** the browser's session ends and the login page appears

#### Scenario: From any page
- **WHEN** the owner is on any page of the UI
- **THEN** the Account page can be opened with one action

### Requirement: Password change ends other sessions
The owner SHALL be able to change the password after entering the current one. All other sessions SHALL end. A change MUST NOT overwrite a password that was reset in the meantime.

#### Scenario: Two browsers
- **WHEN** browser A changes the password while browser B is logged in
- **THEN** A stays logged in and B is sent to the login page on its next request

#### Scenario: Reset during a change
- **WHEN** the password is reset on the host while a change request is being processed
- **THEN** the reset password stays valid and the change is refused

### Requirement: Default deny
Every route except the health endpoint, login, logout, static files and the setup page while unconfigured SHALL refuse requests without a valid session. This SHALL include routes added later. There MUST NOT be a setting that turns the login off.

#### Scenario: New route
- **WHEN** a route is added without any auth code
- **THEN** an anonymous request to it is refused

### Requirement: Refusals fit the caller
Anonymous page requests SHALL be redirected to login and return to the original page afterwards. Background requests SHALL receive 401 and send the browser to login. Login HTML MUST NOT appear inside a page fragment.

#### Scenario: Session expires while the dashboard polls
- **WHEN** the session is gone and the next status poll runs
- **THEN** the browser opens the login page and returns to the dashboard after login

### Requirement: Cross-site writes are refused
A page from another origin MUST NOT be able to change state with the owner's session. This SHALL also hold over plain HTTP.

#### Scenario: Foreign origin
- **WHEN** a state-changing request arrives with a foreign origin and a valid session cookie
- **THEN** it is refused with 403 and nothing changes

### Requirement: Login throttling
The system SHALL throttle repeated failed logins per client with 429 and a retry time, without a permanent lockout. IPv6 addresses in the same /64 network SHALL count as one client. Failures SHALL be logged with the client address and never the password.

#### Scenario: Repeated failures
- **WHEN** one client fails to log in 5 times within a minute
- **THEN** its next attempt gets 429 with a retry time

#### Scenario: Rotating IPv6 addresses
- **WHEN** a client uses a new address from the same /64 network for every attempt
- **THEN** the attempts share one limit

### Requirement: Malformed forms are refused
Login and setup forms that are too large or have too many fields SHALL be refused with a client error.

#### Scenario: Too many fields
- **WHEN** an anonymous client posts a login form with 25 fields
- **THEN** the response is 413 and no server error is logged

### Requirement: Sessions work on a home network
Login SHALL work over plain HTTP on a LAN address and behind an HTTPS proxy. The session cookie SHALL be hidden from scripts and marked secure only over HTTPS. Instances on the same host SHALL keep separate sessions.

#### Scenario: Two instances on one host
- **WHEN** the owner is logged in to two instances on different ports and logs out of one
- **THEN** the other session stays active

### Requirement: Host recovery
Someone with host access SHALL be able to reset the password without knowing the old one and without restarting the container.

#### Scenario: Forgotten password
- **WHEN** the operator runs the recovery command in the container
- **THEN** the new password works immediately and all earlier sessions are ended

### Requirement: Refused requests cannot forge log lines
Text from a request without a valid session SHALL be logged on one line, with line breaks and other characters that are not printable escaped.

#### Scenario: Line break in the path
- **WHEN** an anonymous client sends a refused request whose path contains an encoded line break and an invented log line
- **THEN** the log has one line for this request, and the line break is shown as `\n`
