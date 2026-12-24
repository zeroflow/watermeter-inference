# reading-health Specification

## Purpose

Defines once, for all outputs, whether the displayed meter reading can be trusted, so that Home Assistant and the dashboard never disagree.

## Requirements

### Requirement: One health result
The system SHALL derive a single health result with a problem flag, a reason code, a plain-language reason and the time of the last accepted reading. Home Assistant, the dashboard and the status API SHALL use this result.

#### Scenario: Same answer everywhere
- **WHEN** the pipeline fails
- **THEN** Home Assistant and the dashboard report a problem with the same reason

### Requirement: Failed pipeline is a problem
The health result SHALL be a problem while the pipeline status is FAILED or STALE.

#### Scenario: Camera unreachable
- **WHEN** the camera cannot be reached
- **THEN** the health result is a problem that names the camera

### Requirement: Endless rejections are a problem
The health result SHALL be a problem when a configurable number of consecutive readings was rejected, even if images and recognition work.

#### Scenario: Every reading rejected
- **WHEN** 10 readings in a row are rejected with the default setting
- **THEN** the health result is a problem that names the rejection reason

### Requirement: An old reading is a problem
The health result SHALL be a problem when the last accepted reading is older than a configurable limit. Without a setting, the limit SHALL be three reading intervals but at least 30 minutes with cyclic readings, and 12 hours when readings are only triggered by MQTT.

#### Scenario: No trigger arrives
- **WHEN** no reading was triggered for longer than the limit
- **THEN** the health result becomes a problem without any new reading

#### Scenario: Unchanged meter value
- **WHEN** no water is used and readings are accepted with the same value
- **THEN** the health result is not a problem

### Requirement: Start-up grace period
After a start, the age of the last reading SHALL NOT raise a problem until a first reading could reasonably have completed. Other failures SHALL be reported immediately.

#### Scenario: Restart after a long downtime
- **WHEN** the service starts with a last reading from two days ago
- **THEN** no age problem is reported during the grace period, and one is reported afterwards if no reading was accepted

### Requirement: Unfinished setup is named
If no models, detection regions or camera are configured, the reason SHALL say that setup is incomplete.

#### Scenario: Fresh install
- **WHEN** no detection regions are configured
- **THEN** the reason says that setup is not finished
