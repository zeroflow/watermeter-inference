## ADDED Requirements

### Requirement: Refused requests cannot forge log lines
Text from a request without a valid session SHALL be logged on one line, with line breaks and other characters that are not printable escaped.

#### Scenario: Line break in the path
- **WHEN** an anonymous client sends a refused request whose path contains an encoded line break and an invented log line
- **THEN** the log has one line for this request, and the line break is shown as `\n`
