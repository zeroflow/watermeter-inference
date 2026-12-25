# container-runtime Specification

## Purpose

Keeps the container observable and well behaved on a small home server that runs unattended.

## Requirements

### Requirement: Built-in health check
The image SHALL include a health check that works without a compose file.

#### Scenario: Plain docker run
- **WHEN** the image is started with `docker run`
- **THEN** Docker reports the container as healthy once the web UI answers

### Requirement: Limited log size
The provided compose file SHALL limit the size of container logs.

#### Scenario: Months of operation
- **WHEN** the container runs for months
- **THEN** its Docker logs stay below the configured limit

### Requirement: Training does not take down readings
The documentation SHALL give a tested memory limit for training. If training runs out of memory, readings SHALL continue after an automatic restart.

#### Scenario: Out of memory
- **WHEN** a training job exceeds the memory limit
- **THEN** the container restarts and readings continue with the previous state

### Requirement: No core dumps
The container MUST NOT write core dumps, because they can contain passwords.

#### Scenario: Crash of the app
- **WHEN** the app process crashes
- **THEN** no core dump is left in the container or its volumes

### Requirement: Background instances return after a reboot
An instance started in the background, including the debug instance, SHALL start again after a host reboot.

#### Scenario: Host reboot
- **WHEN** the host reboots while the debug instance runs in the background
- **THEN** the instance is running again afterwards
