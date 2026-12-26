## ADDED Requirements

### Requirement: Only the owner can read a new configuration
The configuration file SHALL be created with mode 0600. Saving SHALL change the mode 0644, which older versions created, to 0600 before the new content is written, and SHALL keep every other mode, access lists, and the mode of a file that belongs to another user. Temporary and backup copies MUST NOT be readable for more users than the file. The service MUST NOT lose access to the file, and a file system without modes MUST NOT make a save fail.

#### Scenario: First start
- **WHEN** the container starts with an empty configuration directory
- **THEN** `config.yaml` belongs to the configured user and has mode 0600

#### Scenario: Save on an existing install
- **WHEN** the file has mode 0644 and the owner saves an MQTT password
- **THEN** the file has mode 0600, and the password was never in a file that others can read

#### Scenario: Mode set on purpose
- **WHEN** the file has mode 0640 and the owner saves a setting
- **THEN** the mode is still 0640

#### Scenario: Network share without modes
- **WHEN** the file system refuses or ignores a change of the mode
- **THEN** the setting is saved
