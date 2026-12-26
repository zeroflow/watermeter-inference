# Spec Delta

## ADDED Requirements

### Requirement: Active means that the model reads
The app SHALL call a model active only while it reads the digits or the dials. A model that is only named in the config SHALL NOT be called active: while the dials are read by the needle, while the model is refused, while its file is missing, and while a saved change waits for a restart.

#### Scenario: Dials read by the needle
- **WHEN** `arrows_mode` is `calibrated` or `opencv` and the config names a dial model
- **THEN** the model list of the API has no active dial model, and names the method and the configured model separately

#### Scenario: Refused or missing digit model
- **WHEN** the configured digit model is refused, or its file does not exist
- **THEN** there is no active digit model, and a refused one comes with its reason, without a path

#### Scenario: Search for wrong labels
- **WHEN** the dials are read by the needle and the user searches for wrong labels of dials
- **THEN** the result does not say that a model read the images

### Requirement: Activating never changes the reading method
Activating a dial model SHALL save it in the config and SHALL NOT change `arrows_mode`. The answer SHALL say whether the model reads now, and if not, why.

#### Scenario: Dials read by the needle
- **WHEN** a dial model is activated while the needles are read
- **THEN** the readings go on as before, and the answer says that the model is not in use and how to use it

#### Scenario: Refused model
- **WHEN** a model is activated that does not fit
- **THEN** the answer says that it was saved but cannot be used, with the reason

## MODIFIED Requirements

### Requirement: A model with damaged metadata stays visible
The model list SHALL show a model whose metadata cannot be read and say so. Such a model SHALL NOT be activated or archived, and the answer to activating SHALL name the file.

#### Scenario: List
- **WHEN** `metadata.json` of a model is empty
- **THEN** the Training page shows the model with the reason, its log and, unless it is active or selected in the config, a way to delete it

#### Scenario: Activate
- **WHEN** somebody activates it through the API
- **THEN** the config stays unchanged and the message names `metadata.json`
