## ADDED Requirements

### Requirement: The app works without a broker
If MQTT was skipped, readings SHALL start by themselves at the stored interval, nothing SHALL be sent to Home Assistant, and neither Home nor the health result SHALL report the missing broker. Existing settings SHALL stay as they are unless the user skips the step.

#### Scenario: Skipped
- **WHEN** the MQTT step was skipped with a stored interval of 300 seconds
- **THEN** a reading starts every 300 seconds, and Home reports no problem about MQTT

#### Scenario: Existing install
- **WHEN** an install with a broker is updated
- **THEN** its trigger, broker and publishing are unchanged
