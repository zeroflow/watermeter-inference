## ADDED Requirements

### Requirement: MQTT can be skipped in the setup
The MQTT step of the setup SHALL say that it is optional, SHALL offer to skip it, and SHALL say what that means. Skipping SHALL end the step. The step SHALL then say that MQTT was left out and how to set it up later. The offer SHALL NOT be shown once a broker is stored.

#### Scenario: Skip in the first setup
- **WHEN** the user skips the step after drawing the dials
- **THEN** the end of the setup appears and names entering the value as the next step

#### Scenario: Broker typed, then skipped
- **WHEN** the user has typed a broker and selects the skip button
- **THEN** the page asks before it drops the text

## MODIFIED Requirements

### Requirement: Corrections are confirmed with both values
The field for the reading SHALL be prefilled like the one on Home until the user changes it. Setting the reading SHALL ask for confirmation with the old and the new value and state that the next reading is checked against the new one. Resetting it SHALL state which value is forgotten and that the next reading is accepted unchecked.

#### Scenario: Set the reading
- **WHEN** the reading is 12.3000 and the user enters 12,5
- **THEN** the confirmation names 12.3000 and 12.5000, and nothing changes if it is declined

#### Scenario: No accepted reading yet
- **WHEN** no reading was accepted yet
- **THEN** the confirmation says so instead of showing an old value

#### Scenario: Typed before the suggestion arrives
- **WHEN** the user has typed into the field before the page knows the value
- **THEN** the typed text stays

### Requirement: Start models are marked where they are chosen
The model list SHALL mark every start model that comes with the app as only meant for collecting images. The page that ends the setup SHALL name entering the value first, with a button that leads there. While a start model is active, it SHALL say that readings alone cannot give the value, and that own images and models come next. With own models, the text about three agreeing readings SHALL stay.

#### Scenario: Model list
- **WHEN** the Training page lists a start model and a trained model
- **THEN** only the start model is marked, whether it is active or not

#### Scenario: End of the first setup
- **WHEN** the setup is finished with the start models
- **THEN** the page says that the value has to be entered, and why
