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

### Requirement: Restart after a hanging recognition
If the recognition hangs after it has worked since the start, the service SHALL publish the problem and end with an error, so that the restart policy of the container starts it again. If it has not worked since the start, the service SHALL keep running and keep reporting the problem, and MUST NOT restart in a loop.

#### Scenario: Hang during operation
- **WHEN** the recognition hangs after accepted readings, and the container has a restart policy
- **THEN** the problem is published, the container restarts, and readings continue from the stored value

#### Scenario: Hang after the restart
- **WHEN** the first recognition after a start hangs
- **THEN** the service stays up, the problem stays on, and the web UI can still be opened

### Requirement: Clear message for an unreadable configuration
If `config.yaml` cannot be read or is empty, the service SHALL end with a message that names the file, the position of the error and the repair. The message MUST NOT quote the content.

#### Scenario: Syntax error
- **WHEN** the container starts with a `config.yaml` that is not valid YAML
- **THEN** the last lines of the log name the line and column, without a traceback
