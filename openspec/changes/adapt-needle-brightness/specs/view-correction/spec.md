# Spec Delta

## ADDED Requirements

### Requirement: A dark picture can be suggested for
If no `value_min` is set and the needles are too dark for the usual limit, the app SHALL try again with a limit that follows the needles before it refuses. An image that gives a suggestion with the usual limit SHALL give the same one as before.

#### Scenario: Dark picture
- **WHEN** the dials and their marks are visible and the needles are darker than the usual limit
- **THEN** a correction is suggested

#### Scenario: Saved regions in a dark picture
- **WHEN** a correction is saved for a dark picture with saved regions that fit
- **THEN** the dials are found and the regions move along

#### Scenario: Dark picture of the housing
- **WHEN** the reference image is dark and shows no dial
- **THEN** nothing is suggested
