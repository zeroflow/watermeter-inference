# dial-calibration Specification

## Purpose

Finds the point around which each needle turns in the camera image, tells the owner how far the result can be trusted, and keeps a good calibration from being replaced by a worse one.

## Requirements

### Requirement: Calculated centres rest on measured ones
If a needle turned too little to measure its centre, the centre SHALL be calculated from the measured centres of the other dials. A centre set by hand SHALL be used for this only if the centre of its own dial could not be measured. For its own dial, a centre set by hand SHALL be used in any case.

#### Scenario: Wrong centre set by hand
- **WHEN** the slowest dial hardly turned, the second dial turned enough, and the centre of the second dial was set by hand 16 px beside the right one
- **THEN** the slowest dial is read right on its whole scale, within 0.2

#### Scenario: Centre set by hand is the only one
- **WHEN** no other centre could be measured and one was set by hand
- **THEN** the calibration uses it for the other dials

### Requirement: A doubtful centre set by hand is named
If a centre set by hand lies so far beside the measured one that readings move by more than 0.1, the Calibration page SHALL name the dial and the distance and say how to return to the automatic centre.

#### Scenario: Centre 16 px off
- **WHEN** a calibration finishes with such a centre for A2
- **THEN** the page names A2 and the button "Use automatic centre", and does not suggest collecting images again

#### Scenario: Small correction
- **WHEN** the centre set by hand is 3 px beside the measured one
- **THEN** the page says nothing about it

### Requirement: The page says where a dial was seen
For a dial with a calculated centre, the Calibration page SHALL say near which numbers the needle was seen while images were collected, and how far readings can be off elsewhere. This SHALL NOT count as a problem.

#### Scenario: A day of normal use
- **WHEN** the slowest dial moved from 4 to 5 during the collection
- **THEN** its card names 4 and 5, and the calibration counts as successful

#### Scenario: Calibration of an earlier version
- **WHEN** the stored calibration does not say where the needle was seen
- **THEN** the page works as before

### Requirement: A clearly worse calibration is not used
A new calibration SHALL be compared with the present one on the same images. If a dial then contradicts the next one by over 0.05 more on average, and by 0.1 or more at all, the present calibration SHALL stay, and the page SHALL give both numbers and name a way to use a new calibration in any case. This SHALL NOT apply after the owner set or released a centre, or for a dial whose box was moved. The page SHALL show both numbers after a successful calibration as well.

#### Scenario: New calibration fits worse
- **WHEN** a dial contradicts by 0.03 with the present calibration and by 0.22 with the new one
- **THEN** readings go on with the present one, and the page says why

#### Scenario: Owner releases a centre
- **WHEN** the owner selects "Use automatic centre"
- **THEN** the new calibration is used in any case

#### Scenario: First calibration
- **WHEN** there is no calibration yet
- **THEN** the new one is used

### Requirement: Existing calibrations stay valid
A calibration file of an earlier version SHALL give the same readings after the update, without any step by the owner.

#### Scenario: Update
- **WHEN** an install with a calibration is updated
- **THEN** all dials are calibrated and are read as before
