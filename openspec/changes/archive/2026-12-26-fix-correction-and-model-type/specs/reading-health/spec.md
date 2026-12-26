# Spec Delta

## ADDED Requirements

### Requirement: A refused model is a problem
If an active model exists but cannot be used, the health result SHALL be a problem at once, with the reason `model_refused`, the name of the model and the cause, without a path. The last accepted value SHALL stay. The problem SHALL end when a model that can be used is loaded.

#### Scenario: Class list does not fit
- **WHEN** the active digit model has 11 outputs and the config lists 10 classes
- **THEN** the problem sensor is on, and the message names the model and both numbers

#### Scenario: New install without models
- **WHEN** the file of the model does not exist
- **THEN** the health result says that the setup is not finished, as before
