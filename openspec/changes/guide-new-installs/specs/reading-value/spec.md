# Spec Delta

## MODIFIED Requirements

### Requirement: The first value is certain
Without a previous value, a reading SHALL be accepted only if all digits are clear, the last wheel cannot be turning, and three such readings in a row agree. Until then nothing SHALL be published, and the status SHALL say that the meter value can be entered by hand, which ends the wait. Meters without dials and meters without digits are exempt from the check of the wheel. If the active digit model is a start model that comes with the app, no reading SHALL give the first value: it SHALL be entered by hand, and Home SHALL say so. After that the normal rules apply. A missing first value SHALL become a problem by the limits that already exist.

#### Scenario: Black image
- **WHEN** there is no previous value and the camera delivers black images, whose digits have a confidence below 40 %
- **THEN** nothing is published, and the health result becomes a problem after the usual number of rejections

#### Scenario: One wrong first reading
- **WHEN** one digit of the first reading is wrong although it is clear, and the next three readings are right and agree
- **THEN** only the right value is published

#### Scenario: Install while the wheel turns
- **WHEN** the first readings show 013 with the dials at 0.9500
- **THEN** nothing is published and the message asks for the meter value

#### Scenario: Install at rest
- **WHEN** an own digit model is active and three readings show the same clear digits with the dials at 0.3400
- **THEN** the third one is accepted

#### Scenario: Start model that repeats its mistake
- **WHEN** a start model reads a meter at 33.333 as 88.333 in every reading
- **THEN** nothing is published, Home says that the value has to be entered, and the problem sensor turns on after the usual limits

#### Scenario: Value entered with a start model
- **WHEN** a start model is active and the owner enters 33.333
- **THEN** it counts at once, and the next readings are checked against it as with any other model

#### Scenario: Update of an install on a start model
- **WHEN** an install with a stored value and an active start model is updated
- **THEN** the value stays, readings go on by the normal rules, and no new problem is reported

#### Scenario: Value entered by hand
- **WHEN** the owner enters the meter value while the first value is awaited
- **THEN** it is accepted at once and the next reading is checked against it

#### Scenario: One-shot mode
- **WHEN** the one-shot mode reads the same images as before the update
- **THEN** its output and exit code are unchanged
