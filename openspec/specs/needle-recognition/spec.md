# needle-recognition Specification

## Purpose

Decides which pixels of a dial belong to the needle, in light and dark pictures, so that the tip of the needle is found and a crop without a needle is noticed.

## Requirements

### Requirement: The brightness limit follows the needle
If no `value_min` is set, the lowest brightness that counts as needle SHALL be derived from the brightness of the needle in the same image. It SHALL never be higher than 50 and never lower than 25.

#### Scenario: Dark picture
- **WHEN** the tip of a needle crosses a printed number in a dark picture and has a brightness of 40
- **THEN** the tip counts as needle, and the dial is read within 0.1

#### Scenario: Light picture
- **WHEN** the needle has a brightness of 120 or more
- **THEN** the same pixels count as with a limit of 50

#### Scenario: Images in a row
- **WHEN** the needle stands still and only the noise of the image changes
- **THEN** the limit changes by no more than 3

### Requirement: A set limit is used as it is
If `value_min` is set, exactly this limit SHALL apply everywhere, whatever the picture looks like and however the calibration was made.

#### Scenario: Update with a set limit
- **WHEN** an install with `value_min: 50` or `value_min: 30` is updated
- **THEN** the same pixels count as needle as before

#### Scenario: Another needle colour
- **WHEN** `hue_ranges` is set to blue and `value_min` is not set
- **THEN** the limit follows the brightness of the blue needle

### Requirement: A crop without a needle is still noticed
The lower limit in a dark picture SHALL NOT make the app take print, shadow, noise or dirt for a needle.

#### Scenario: Housing
- **WHEN** the box of a dial shows only the housing
- **THEN** the app says that hardly any needle colour was found

#### Scenario: Dial without a visible needle
- **WHEN** the crop shows a light or dark face with numbers, scattered reddish pixels and no needle
- **THEN** the app says that hardly any needle colour was found
