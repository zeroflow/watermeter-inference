# Spec Delta

## ADDED Requirements

### Requirement: Start models do not move the value by a digit
While a start model that comes with the app reads the digits of a meter with dials, no number of agreeing readings SHALL move the last value by 0.5 m³ or more in either direction, whatever the limits in the config are. Refused readings SHALL become a problem by the limits that already exist. With an own model nothing SHALL change.

#### Scenario: Same misreading for two days
- **WHEN** 33.333 was entered and a digit is misread in the same way for two days, one too low, too high, or in the tens
- **THEN** 33.333 stays and the problem sensor is on

#### Scenario: Meter without dials
- **WHEN** a start model reads a meter without dials
- **THEN** one unit up counts by the usual rules, and every other step is refused

#### Scenario: Water flows meanwhile
- **WHEN** a digit is read one too low while 0.8 m³ flow
- **THEN** the last value stays, although the readings come close to it

#### Scenario: Normal use and small corrections
- **WHEN** water flows normally, or a first dial that was misread by 0.1 m³ is right again after a few minutes
- **THEN** the readings count as with an own model

#### Scenario: Single mistake
- **WHEN** one reading is refused because of a misread digit and the next one is right
- **THEN** the next one counts

#### Scenario: More use during a downtime
- **WHEN** 0.8 m³ flowed while the app was off
- **THEN** the readings are refused until the value is entered, and count again afterwards

### Requirement: Low readings of a start model are doubted
While a start model reads the digits, readings that go on from one that was 0.5 m³ or more too low SHALL stay refused, also when they come close to the last value or pass it. A smaller fall SHALL only move the value if too little water can have flowed since then for a digit that is one too low.

#### Scenario: Reading passes the last value
- **WHEN** a digit is read one too low, and the use lifts the readings from 33.25 over the last value 33.95
- **THEN** 33.95 stays

#### Scenario: Restart during the misreading
- **WHEN** the app restarts while the readings are 0.35 m³ below a value that is hours old
- **THEN** the value stays

## MODIFIED Requirements

### Requirement: The first value is certain
Without a previous value, a reading SHALL be accepted only if all digits are clear, the last wheel cannot be turning, and three such readings in a row agree. Until then nothing SHALL be published, and the status SHALL say that the meter value can be entered by hand, which ends the wait. Meters without dials and meters without digits are exempt from the check of the wheel. If the active digit model is a start model that comes with the app, no reading SHALL give the first value: it SHALL be entered by hand, and Home SHALL say so. After that the readings count again. A missing first value SHALL become a problem by the limits that already exist.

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
- **THEN** it counts at once, and the next readings are checked against it

#### Scenario: Update of an install on a start model
- **WHEN** an install with a stored value and an active start model is updated
- **THEN** the value stays, normal readings go on, and no new problem is reported

#### Scenario: Value entered by hand
- **WHEN** the owner enters the meter value while the first value is awaited
- **THEN** it is accepted at once and the next reading is checked against it

#### Scenario: One-shot mode
- **WHEN** the one-shot mode reads the same images as before the update
- **THEN** its output and exit code are unchanged
