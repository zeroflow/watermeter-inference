# secret-protection Specification

## Purpose

Keeps stored credentials on the server: the owner can set, replace and clear them, but no page, API response or log line reveals them.

## Requirements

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

### Requirement: Environment credentials stay with their broker
While an MQTT credential in effect comes from the environment, the web interface SHALL refuse to change a saved broker address or port. A credential comes from the environment if `MQTT_PASSWORD` is set, or if the username or password in the resulting configuration contains a `${VAR}` reference. The refusal SHALL be an HTTP 400 that says to change the broker in `config.yaml` on the host. If the saved configuration cannot be read, the broker counts as changed.

#### Scenario: Changing the broker with MQTT_PASSWORD set
- **WHEN** `MQTT_PASSWORD` is set and the owner saves another broker address or port in the form or the YAML editor
- **THEN** saving is refused with that instruction and the file is unchanged, also if a new password is entered

#### Scenario: Removing the broker
- **WHEN** a save empties or removes a saved broker, with or without environment credentials
- **THEN** saving is refused with that instruction, so that a second save cannot count as the first setup

#### Scenario: Replacing the reference together with the broker
- **WHEN** `MQTT_PASSWORD` is not set, and the owner saves another broker and replaces every stored reference by a typed value
- **THEN** the change is saved

#### Scenario: Other settings
- **WHEN** the lock applies and the owner saves other settings with the broker and port unchanged
- **THEN** they are saved

#### Scenario: Locked form
- **WHEN** the lock applies and the owner opens the MQTT form
- **THEN** broker and port are read-only and a short reason is shown

### Requirement: First setup works with environment credentials
A missing or empty broker, or the shipped placeholder `192.168.x.x`, SHALL count as no saved broker, so that the lock does not apply.

#### Scenario: Fresh install with MQTT_PASSWORD
- **WHEN** `MQTT_PASSWORD` is set, the configuration is the shipped one, and the owner enters a broker in the form or the YAML editor
- **THEN** it is saved, and the lock applies from then on

### Requirement: References are only kept after the first setup
Once a broker is saved, saving the MQTT form or the YAML editor SHALL accept a `${VAR}` reference only if the same value is already stored in the same field, username or password. The connection test SHALL resolve a reference only under the same condition and only for the saved broker. A username or password that is not text SHALL be refused.

#### Scenario: Adding a reference
- **WHEN** a broker is saved and the owner saves a new or changed reference as username or password
- **THEN** saving is refused with the instruction to add it in `config.yaml` on the host

#### Scenario: Reference stored in another field
- **WHEN** the connection test or a save uses a reference in the password that is stored only in the username or in another `mqtt` field
- **THEN** it is refused and nothing is sent

#### Scenario: Keeping a reference
- **WHEN** the owner saves other settings and leaves a stored reference unchanged
- **THEN** the settings are saved and the reference stays

### Requirement: Only MQTT variables are referenced
References in the MQTT username and password SHALL only use names that start with `MQTT_`. Saving the MQTT form or the YAML editor and the connection test SHALL refuse other names with a message that states the rule. The service SHALL keep running with a configuration that was edited by hand and uses other names.

#### Scenario: Another variable
- **WHEN** the owner saves or tests the username or password `${HF_TOKEN}`
- **THEN** the request is refused, the message names the rule, and nothing is saved or sent

#### Scenario: Existing configuration with another name
- **WHEN** the service starts with a hand-edited password `${BROKER_PW}`
- **THEN** it runs as before, and the next save of the MQTT form or the YAML editor asks to rename the variable
