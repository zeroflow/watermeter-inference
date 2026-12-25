# Spec Delta

## ADDED Requirements

### Requirement: Uncertain readings wait for an answer during a broker outage
A reading that needs a confirmation SHALL stay pending while the broker is unreachable. The request SHALL be sent once after the reconnect if the reading still waits. The time limit SHALL count from the reading, and a reading without a valid answer by then SHALL be discarded.

#### Scenario: Broker returns in time
- **WHEN** a reading needs a confirmation while the broker is offline, and the broker returns within the time limit
- **THEN** the request is sent once and the answer decides about the reading

#### Scenario: Broker stays away
- **WHEN** the broker is still offline at the time limit
- **THEN** the reading is discarded, the earlier value counts, and later readings go on

#### Scenario: Answer that is not understood
- **WHEN** the answer is neither confirm, reject nor a correction with a valid number
- **THEN** the reading keeps waiting and the time limit keeps running

### Requirement: A restart never adopts an unconfirmed value
A value SHALL be stored as the previous value only after it was accepted without a question, confirmed, corrected or set by hand. After a restart the last such value SHALL count, and a reading that was still waiting SHALL be discarded.

#### Scenario: Restart while waiting
- **WHEN** 12.3000 is confirmed, 12.4010 waits for an answer and the service restarts
- **THEN** the previous value is 12.3000 and the next reading is checked against it

#### Scenario: Restart while the first value waits
- **WHEN** no value was ever confirmed and the service restarts while the first one waits
- **THEN** there is no previous value

#### Scenario: Restart after the answer
- **WHEN** the waiting value was confirmed or corrected and the service restarts
- **THEN** the confirmed or corrected value is the previous value
