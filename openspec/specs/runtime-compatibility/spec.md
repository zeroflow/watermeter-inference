# runtime-compatibility Specification

## Purpose

Ensures that a runtime update does not silently change meter readings, and that unsupported hardware is reported in plain words.

## Requirements

### Requirement: Unsupported CPU is reported
On a CPU without the required instruction set, the container SHALL stop at start with a message that names the missing feature and says that the CPU is not supported.

#### Scenario: CPU without AVX2
- **WHEN** the container starts on a CPU without AVX2
- **THEN** the log explains the reason, and no illegal-instruction crash occurs

### Requirement: Existing models keep working
Models trained or installed with an earlier version SHALL load without conversion or retraining.

#### Scenario: Update with own models
- **WHEN** an install with its own trained models is updated
- **THEN** the same models are active and readings continue

### Requirement: Readings stay the same
A runtime update MUST NOT change accepted meter readings for the same images.

#### Scenario: Comparison on archived images
- **WHEN** the same archived images are read before and after the update
- **THEN** every accepted total is identical within the resolution of the smallest dial

### Requirement: Existing file ownership is kept
After an update, the container SHALL read and write existing configuration, data and models with the configured user and group ids.

#### Scenario: Default user id
- **WHEN** an install with files owned by user id 1000 is updated
- **THEN** the container writes to them and new files have the same owner
