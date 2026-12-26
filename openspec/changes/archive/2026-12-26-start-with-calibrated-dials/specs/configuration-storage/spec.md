# Spec Delta

## ADDED Requirements

### Requirement: New installs start with calibrated dials
The config that a first start creates SHALL set `inference.arrows_mode` to `calibrated`. A config without this setting SHALL read the dials with the dial model. An update SHALL NOT rewrite an existing config.

#### Scenario: First start
- **WHEN** the container starts without a `config.yaml`
- **THEN** the created file has `arrows_mode: calibrated`

#### Scenario: Update of an old config without the setting
- **WHEN** an install whose config has no `arrows_mode` gets the new image
- **THEN** the file is unchanged and the dials are read with the dial model
