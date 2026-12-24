# Spec Delta

## Purpose

Keeps stored credentials on the server: the owner can set, replace and clear them, but no page, API response or log line reveals them.

## ADDED Requirements

### Requirement: Stored secrets are never returned
No response, page or log line SHALL contain the stored MQTT password or credentials embedded in the camera URL. The UI SHALL show whether a value is set.

#### Scenario: Reading the configuration
- **WHEN** a logged-in client reads the configuration through any endpoint or the YAML editor
- **THEN** secrets appear as a placeholder and the rest of the content is complete

#### Scenario: Camera fetch fails
- **WHEN** fetching a camera URL with embedded credentials fails
- **THEN** the log and the UI show the address without the credentials

### Requirement: Environment references stay visible
A secret written as a reference to an environment variable SHALL be shown as that reference, because it is not itself secret.

#### Scenario: Password from the environment
- **WHEN** the stored password is `${MQTT_PASSWORD}`
- **THEN** the UI shows `${MQTT_PASSWORD}`

### Requirement: Saving other settings keeps secrets
Saving a form or the YAML editor with the placeholder unchanged SHALL keep the stored secret and all comments. The placeholder MUST NOT be stored as a value.

#### Scenario: Unrelated change in the YAML editor
- **WHEN** the owner changes the reading interval in the YAML editor and saves
- **THEN** the MQTT password and the comments in the file are unchanged

#### Scenario: Placeholder without a stored secret
- **WHEN** a configuration contains the placeholder but no secret is stored
- **THEN** saving is refused with an explanation

### Requirement: Secrets can be replaced and cleared
The owner SHALL be able to replace a secret with a new value and to clear it explicitly.

#### Scenario: Clearing the password
- **WHEN** the owner clears the MQTT password and saves
- **THEN** the stored password is removed and the UI shows that none is set

### Requirement: Stored secrets go only to their own server
A stored secret SHALL be used only with the server it was saved for. Testing or saving a different address MUST NOT send the stored secret there.

#### Scenario: Test with the stored password
- **WHEN** the owner tests the saved broker without retyping the password
- **THEN** the test uses the stored password

#### Scenario: Test against another broker
- **WHEN** the owner changes the broker address and tests without entering a password
- **THEN** the stored password is not sent and the UI asks for it
