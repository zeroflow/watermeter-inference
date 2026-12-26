# Spec Delta

## ADDED Requirements

### Requirement: Unusable settings are not saved
The config editor SHALL refuse a configuration with a value that the service cannot use, and name the setting and what is expected. The file SHALL stay unchanged. A missing or empty setting SHALL count as its default, and values that work today SHALL still be accepted with their meaning: an empty switch is off, and an empty topic is no topic.

#### Scenario: Text instead of a number
- **WHEN** the owner saves `cyclic_interval: 5 min`
- **THEN** saving is refused with the name of the setting, and the text stays in the editor

#### Scenario: Missing section
- **WHEN** the owner saves a configuration without the `logging` section
- **THEN** it is saved, and the service starts with it

#### Scenario: Log level in small letters
- **WHEN** the owner saves `level: info`
- **THEN** it is saved and used as `INFO`

### Requirement: Unusable settings do not stop the service
If the stored configuration has a value that the service cannot use, the service SHALL start with the default of that setting. The log and the Config page SHALL name the setting without its value. If the setting says where the digits and dials are, no default can replace it: no reading SHALL start, and Home and Home Assistant SHALL report a problem.

#### Scenario: Existing file with an unusable value
- **WHEN** the service starts with `max_reading_age_minutes: soon` in the file
- **THEN** readings run with the default limit, Home works, and the Config page names the setting

#### Scenario: Unusable region
- **WHEN** the service starts with a dial region whose width is text
- **THEN** nothing is read or published as a new value, the problem is on, and the Config page names the setting

#### Scenario: Another setting is changed
- **WHEN** the stored file has an unusable value and the owner saves a detection region
- **THEN** the region is saved
