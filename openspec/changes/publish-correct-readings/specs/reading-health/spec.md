# Spec Delta

## MODIFIED Requirements

### Requirement: An old reading is a problem
The health result SHALL be a problem when the last accepted reading is older than a configurable limit. Without a setting, the limit SHALL be three reading intervals but at least 30 minutes with cyclic readings, and 12 hours when readings are only triggered by MQTT. While a doubtful step waits for agreeing readings, the time SHALL count from the first waiting reading since the last accepted value.

#### Scenario: No trigger arrives
- **WHEN** no reading was triggered for longer than the limit
- **THEN** the health result becomes a problem without any new reading

#### Scenario: Unchanged meter value
- **WHEN** no water is used and readings are accepted with the same value
- **THEN** the health result is not a problem

#### Scenario: Doubtful step with rare readings
- **WHEN** readings come every 15 minutes and a doubtful step is accepted with the third one
- **THEN** the health result is not a problem at any time

#### Scenario: Step that never gets accepted
- **WHEN** steps keep waiting because the readings never agree
- **THEN** the health result becomes a problem when the limit has passed since the first of them
