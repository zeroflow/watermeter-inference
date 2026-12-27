# Spec Delta

## MODIFIED Requirements

### Requirement: Statistics cannot stop the service
A damaged statistics file SHALL NOT keep the service from starting or a reading from finishing. The file SHALL be kept under another name, and the statistics SHALL start again.

#### Scenario: Damaged file at the start
- **WHEN** the metrics contain invalid text or another structure
- **THEN** the service starts, readings run, and the damaged file is still there under another name
