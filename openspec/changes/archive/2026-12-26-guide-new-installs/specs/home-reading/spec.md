# Spec Delta

## MODIFIED Requirements

### Requirement: Findings are explained
Each finding SHALL say what is unusual, whether the shown value counts and what the user can do. Findings about a position SHALL name it with the read value and, if known, the expected one. If readings are refused because they do not fit the last value, the advice SHALL cover the case that the image is clear and the recognition misreads it: send the image to labelling, train a model and activate it. Entering the value SHALL only be offered as the way to end a refusal when that can end it.

#### Scenario: Dials do not match
- **WHEN** A1 reads 1.44 and A2 reads 8.25
- **THEN** the status names both values and the value A1 should be near

#### Scenario: Rejected reading
- **WHEN** a reading is rejected
- **THEN** the status names the rejected value, the reason and the value that is kept

#### Scenario: Unknown finding
- **WHEN** a warning has no prepared explanation
- **THEN** its original text is shown instead of being dropped

#### Scenario: Clear digit misread after the value was entered
- **WHEN** the owner has entered 33.333 and D4, which shows a clear 3, is still read as 8
- **THEN** the status says that the recognition misreads the digit if its image is clear, names labelling and training, and does not say that entering the value ends it

#### Scenario: Digit between two values
- **WHEN** the last digit is turning and two values are possible after a gap
- **THEN** the status names both and says that it ends when the digit is clear or when the value is entered

## ADDED Requirements

### Requirement: Active start models are named
While positions are read by a start model that comes with the app, Home SHALL show a note that names what it reads, says that it is only meant for collecting images, and links to the next steps. The note SHALL NOT be a status or a finding: it SHALL change neither the one status, nor the health result, nor anything sent to Home Assistant. A dial model that is not in use because the dials are read another way SHALL NOT be named.

#### Scenario: Accepted reading with a start model
- **WHEN** a reading is accepted while a start model is active
- **THEN** the status is "accepted", and the note stands beside it

#### Scenario: Next steps
- **WHEN** the note is shown
- **THEN** it names labelling, training and activating, and entering the value only if there is none

#### Scenario: Own models
- **WHEN** both models in use were trained by the owner
- **THEN** there is no note

#### Scenario: Same name, other model
- **WHEN** the active model has the name of a start model but other weights
- **THEN** there is no note

#### Scenario: Existing install
- **WHEN** a start model was copied to the models folder by an earlier version, or renamed there
- **THEN** it is recognised
