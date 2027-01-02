# Spec Delta

## ADDED Requirements

### Requirement: Dials are found in a dark picture
If no `value_min` is set, the search SHALL also find dials whose needles are darker than the usual limit. It SHALL NOT offer dials where none are.

#### Scenario: Dark picture
- **WHEN** the reference image is dark, and four dials with their marks are visible
- **THEN** boxes for four dials are shown

#### Scenario: Dark picture of the housing
- **WHEN** the reference image is dark and shows only the housing
- **THEN** no boxes for dials are shown
