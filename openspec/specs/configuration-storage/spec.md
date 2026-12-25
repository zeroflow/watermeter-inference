# configuration-storage Specification

## Purpose

Makes sure that saving settings never loses or corrupts the configuration, and that references to environment variables behave the same everywhere.

## Requirements

### Requirement: Saving is all or nothing
A crash or full disk while saving MUST leave the previous configuration intact and usable.

#### Scenario: Disk full
- **WHEN** the configuration is saved and the disk is full
- **THEN** the UI reports the error and the old configuration is unchanged

### Requirement: Concurrent saves do not lose changes
Changes to different settings saved at the same time SHALL both be kept.

#### Scenario: Two tabs
- **WHEN** one tab saves a detection region while another saves the arrow mode
- **THEN** the file contains both changes

### Requirement: Stale editor content is not saved silently
If the configuration changed after the YAML editor was opened, saving SHALL be refused with an offer to reload.

#### Scenario: Change in another tab
- **WHEN** the editor was opened before another page changed the configuration
- **THEN** saving reports the conflict and keeps the text in the editor

### Requirement: Environment references work everywhere
A `${NAME}` reference in the MQTT username or password SHALL be resolved for the running service, after a reload, in the one-shot mode and in connection tests, if the name starts with `MQTT_`. The file SHALL keep the reference. In every other field `${NAME}` SHALL stay ordinary text, because those fields are shown.

#### Scenario: MQTT user from the environment
- **WHEN** the MQTT user is configured as `${MQTT_USER}` and the variable is set
- **THEN** the service connects with the value and the file still contains `${MQTT_USER}`

#### Scenario: Reference in another field
- **WHEN** the camera URL, a topic or a device name contains `${NAME}`
- **THEN** it is used as written, and the value of the variable appears nowhere

#### Scenario: Missing variable
- **WHEN** a referenced variable is not set
- **THEN** the log and the MQTT page name the missing variable

#### Scenario: MQTT login with another variable name
- **WHEN** the MQTT username or password references a variable whose name does not start with `MQTT_`
- **THEN** it is not resolved, and the log and the MQTT page name the variable and the rule
