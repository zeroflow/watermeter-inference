# model-files Specification

## Purpose

Defines what a recognition model must prove before it is used, and how its metadata is stored, so that a damaged or unfitting file never gives wrong readings.

## Requirements

### Requirement: The outputs of a model decide how it is read
A dial model with one output SHALL be read as a regressor and every other model as a classifier, whatever its metadata or file name say. Damaged or missing metadata SHALL NOT change a reading.

#### Scenario: Damaged metadata of the active dial model
- **WHEN** `metadata.json` of a regression or classifier dial model is cut off, empty or missing, and the app starts
- **THEN** the dials are read as before

#### Scenario: Damaged metadata of the active digit model
- **WHEN** the same happens to a digit model whose classes are in the config
- **THEN** the digits are read as before

#### Scenario: Metadata names the wrong kind
- **WHEN** the metadata calls a model with one output a classifier, or one with 10 outputs a regressor
- **THEN** the outputs count

#### Scenario: Start models
- **WHEN** a shipped start model is active, with or without its metadata
- **THEN** it is used

### Requirement: A classifier needs a fitting list of classes
A classifier SHALL be used only if the config has one class per output, and the metadata does not list other classes or another order for the same outputs. A digit model with 10 outputs MAY be used with the list of 0 to 9 and NAN, unless its metadata is damaged. Otherwise it SHALL be refused, and no reading SHALL run with it.

#### Scenario: Missing digit
- **WHEN** a digit model was trained without a 7, and the config lists all 11 classes
- **THEN** the model is refused and no value is published from it

#### Scenario: Other order
- **WHEN** the metadata lists the same classes as the config in another order
- **THEN** the model is refused

### Requirement: Metadata is stored as a whole
`metadata.json` SHALL be replaced as a whole or stay as it was, after a training, a failed training, a benchmark and archiving.

#### Scenario: Interrupted write
- **WHEN** writing the metadata is interrupted
- **THEN** the earlier file is unchanged, or there is none

### Requirement: A model with damaged metadata stays visible
The model list SHALL show a model whose metadata cannot be read and say so. Such a model SHALL NOT be activated or archived, and the answer to activating SHALL name the file.

#### Scenario: List
- **WHEN** `metadata.json` of a model is empty
- **THEN** the Training page shows the model with the reason, its log and, unless it is active or selected in the config, a way to delete it

#### Scenario: Activate
- **WHEN** somebody activates it through the API
- **THEN** the config stays unchanged and the message names `metadata.json`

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
