# image-labelling Specification

## Purpose

Lets the owner label many images quickly by keyboard, mouse or touch, without a slip of the finger damaging the training data.

## Requirements

### Requirement: Direct entry
The labelling page SHALL offer a keypad beside the image that works by keyboard, mouse and touch. Entering a complete value SHALL save it and show the next image without a further confirmation.

#### Scenario: Digit
- **WHEN** a digit image is shown and the user presses 7
- **THEN** it is saved as 7 and the next image appears

#### Scenario: Unreadable digit
- **WHEN** a digit image is shown and the user presses N
- **THEN** it is saved as NAN

#### Scenario: Dial
- **WHEN** a dial image is shown and the user presses 3 and then 7
- **THEN** it is saved as 3.7

#### Scenario: Correcting the first press
- **WHEN** the user has pressed only the first digit of a dial value and presses Backspace
- **THEN** the entry is empty again and nothing was saved

### Requirement: No accidental double entry
Input SHALL be ignored while an entry is being saved or the next image is loading.

#### Scenario: Key held down
- **WHEN** the user holds a key down
- **THEN** only the image that was visible when the key was pressed is labelled

### Requirement: Undo
The page SHALL always show an Undo control that reverts the last label or deletion and shows that image again. If nothing can be undone, it SHALL be disabled.

#### Scenario: Wrong label
- **WHEN** the user labels an image as 7 and chooses Undo
- **THEN** the image is unlabelled again, including its helper image of the next dial, and is shown

#### Scenario: Deleted image
- **WHEN** the user deletes an image and chooses Undo
- **THEN** the image is back among the unlabelled images and is shown

#### Scenario: No longer possible
- **WHEN** the image to restore was changed or removed in the meantime
- **THEN** the page says so and no other image is affected

### Requirement: Labels never overwrite an image
Saving a label or undoing it MUST NOT replace another image of the same name.

#### Scenario: Same file name
- **WHEN** the target class already contains an image of that name
- **THEN** both images exist afterwards

### Requirement: Skip
The user SHALL be able to skip an image without labelling it. A skipped image SHALL come back only after the others.

#### Scenario: Skip
- **WHEN** the user skips an image and others are waiting
- **THEN** a different image appears and the skipped one stays unlabelled

### Requirement: Suggested value
If an image carries a suggested label, the page SHALL show it and let the user accept it with one action. It MUST NOT be saved without that action.

#### Scenario: Accept a suggestion
- **WHEN** an image suggests 5 and the user accepts it
- **THEN** it is saved as 5

### Requirement: Remaining images
The page SHALL show how many images are left, separately for digits and dials, as numbers.

#### Scenario: After a label
- **WHEN** a digit is labelled
- **THEN** the number of remaining digits goes down by one
