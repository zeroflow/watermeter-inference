# Spec Delta

## ADDED Requirements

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
