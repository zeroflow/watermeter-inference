# region-search Specification

## Purpose

Finds digits, dials and markers in the reference image, lets the owner name and correct them, and saves them together with the correction of the picture.

## Requirements

### Requirement: Regions can be found with one button
The ROI page SHALL offer to calculate the correction of the picture and to find digits, dials and markers in the reference image in one step. It SHALL show the corrected image with every found box and its name. Nothing SHALL be saved, and no reading SHALL change, before the owner saves.

#### Scenario: First setup
- **WHEN** the camera is set and the owner selects "Find regions"
- **THEN** the image is shown corrected with the found digits, dials and markers, and the saved settings are unchanged

#### Scenario: Cancelled
- **WHEN** the owner cancels after a search
- **THEN** the page shows the saved correction and the saved regions again

#### Scenario: Wheel between two digits
- **WHEN** the last digit wheel is half turned
- **THEN** its box is found like the others

#### Scenario: Image upside down
- **WHEN** the owner selects "Turn by 180°"
- **THEN** the regions are searched again in the turned image

### Requirement: The owner decides what each box is
The order of digits and dials SHALL be a suggestion. The owner SHALL be able to choose the first and the last digit that is read, to choose which dial is A1, to number the dials in any order, and to remove, add and draw boxes before saving. The page SHALL say which dial A1 is by its print. All of this SHALL work with the keyboard and at a width of 360 pixels.

#### Scenario: Only the last three wheels are read
- **WHEN** five wheels were found and the owner selects "Start here" at the third
- **THEN** the third wheel is D1, the fifth is D3, and the first two are shown as not read

#### Scenario: Another dial is the first
- **WHEN** the owner selects "This is A1" at the second dial
- **THEN** the other dials are renamed in their order around the meter

#### Scenario: Wheel missing at the end
- **WHEN** the last wheel was not found and the owner selects "Add on the right"
- **THEN** a box with the size and distance of the others is added there

### Requirement: The result claims no more than was found
The page SHALL state how many digits and dials were found and ask to compare this with the meter. For each kind that was not found it SHALL say so and how to go on. Steps without regions SHALL stay open.

#### Scenario: Only dials
- **WHEN** dials were found but no digits
- **THEN** the page says so, the dials can be saved, and the step "Digits" stays open

#### Scenario: Three of four dials
- **WHEN** three dials were found
- **THEN** the page says "3 dials", asks to compare, and offers to draw another one

#### Scenario: Meter without dials
- **WHEN** the correction cannot be calculated and the digits are level in the image
- **THEN** the page gives the reason, shows the digits in the image as corrected now, and saving them leaves the correction unchanged

### Requirement: Nothing is found where no meter is
If the image does not clearly show a row of digits or dials with their scale, the app SHALL offer no boxes for it.

#### Scenario: Housing in the picture
- **WHEN** the reference image shows only the housing
- **THEN** no boxes are shown, and the page names the reasons and the way by hand

#### Scenario: Other regular rows
- **WHEN** the image shows printed text or a tiled wall, and no meter
- **THEN** no digits are found

### Requirement: Saved regions that fit are kept
If regions are saved, the page SHALL say for each kind whether they fit the image, and SHALL let the owner choose between the saved and the found ones. Saved regions that fit SHALL be the default. It SHALL say that new dial boxes need a new calibration.

#### Scenario: Camera unmoved
- **WHEN** the saved dials lie on the found ones
- **THEN** the page says that they fit, and saving without another choice keeps them

#### Scenario: Camera moved
- **WHEN** the saved regions belong to an earlier camera position and a new reference image was loaded
- **THEN** the found ones are chosen, and as many digits are suggested as were saved

#### Scenario: Fewer dials than saved
- **WHEN** four dials are saved and three were found
- **THEN** the page names both numbers, the saved dials are the default, and no name is changed by itself

#### Scenario: Reload after a camera move
- **WHEN** the owner selects "Reload image" in the step "Find regions"
- **THEN** the same happens as with "Reload image" above the image, including the question whether the camera was moved

#### Scenario: Kind not found
- **WHEN** digits are saved and none were found
- **THEN** the saved digits are not deleted

### Requirement: Everything is saved together
The correction and all chosen regions SHALL be saved in one change. A reading SHALL use either all old or all new values. A kind that the page did not show in its list SHALL NOT be stored. If a part cannot be saved, or the reference image or the saved regions changed since the search, nothing SHALL be changed, and the page SHALL say why.

#### Scenario: Saved
- **WHEN** the owner selects "Save all"
- **THEN** correction, markers, digits and dials are saved, and none of them has to be checked

#### Scenario: Image replaced meanwhile
- **WHEN** the reference image was replaced in another tab after the search
- **THEN** the save is refused and the page asks to search again

#### Scenario: Collection is running
- **WHEN** images are being collected for the calibration and new dial boxes are saved
- **THEN** the collection goes on, and the calibration at its end uses the new boxes and all collected images

### Requirement: The search does not disturb the app
While regions are searched, readings and pages SHALL keep working. A second search or suggestion, and one during a training, benchmark or calibration, SHALL be refused with the reason.

#### Scenario: Calibration is calculated
- **WHEN** the dials are being calibrated and the owner selects "Find regions"
- **THEN** the page says so, and nothing is searched

### Requirement: Found regions can be tuned
After saving, every region and the correction SHALL be changeable in their own steps, as if they had been set by hand.

#### Scenario: One pixel to the left
- **WHEN** the owner moves a found box by one pixel in the step "Digits" and saves
- **THEN** only the digits are saved anew

### Requirement: Dials are found in a dark picture
If no `value_min` is set, the search SHALL also find dials whose needles are darker than the usual limit. It SHALL NOT offer dials where none are.

#### Scenario: Dark picture
- **WHEN** the reference image is dark, and four dials with their marks are visible
- **THEN** boxes for four dials are shown

#### Scenario: Dark picture of the housing
- **WHEN** the reference image is dark and shows only the housing
- **THEN** no boxes for dials are shown
