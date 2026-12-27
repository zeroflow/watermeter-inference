## MODIFIED Requirements

### Requirement: A start model gives no first value
If the active digit model is a start model that comes with the app, no reading SHALL give the first value: it SHALL be entered by hand, and Home SHALL say so and offer it. After that the readings count again.

#### Scenario: Start model that repeats its mistake
- **WHEN** a start model reads a meter at 33.333 as 88.333 in every reading
- **THEN** nothing is published, Home says that the value has to be entered, and the problem sensor turns on after the usual limits

#### Scenario: Value entered with a start model
- **WHEN** a start model is active and the owner enters 33.333
- **THEN** it counts at once, and the next readings are checked against it

#### Scenario: Update of an install on a start model
- **WHEN** an install with a stored value and an active start model is updated
- **THEN** the value stays, normal readings go on, and no new problem is reported
