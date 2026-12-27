# training-images Specification

## Purpose

Decides which images of the readings are kept for training, so that they show many different states of the meter without filling the disk or disturbing a reading.

## Requirements

### Requirement: No limit per class
The collection SHALL keep every image that is not a duplicate, however many of its class exist. A configured limit per class SHALL be accepted and have no effect.

#### Scenario: Config of an older version
- **WHEN** the config contains `quota_per_class: 10` and a class already has 10 images
- **THEN** a different image of that class is kept, and no setting is reported as unusable

#### Scenario: Unusable old limit
- **WHEN** `quota_per_class` is 0 or text
- **THEN** the service starts, collects, and does not report the setting

### Requirement: Duplicates
An image SHALL count as a duplicate only if a kept image of the same digit or dial looks the same and no known reading contradicts it: digits have the same class, dials are less than 0.05 apart or, without exact readings, in the same class. For a dial image without a reading nothing SHALL count as a duplicate.

#### Scenario: Standing meter
- **WHEN** the same state of the meter is read again and again
- **THEN** the further images are not kept

#### Scenario: Dial moved on
- **WHEN** a dial reads 3.52 and the kept images of this dial read 3.40 and lower
- **THEN** the image is kept

#### Scenario: Across zero
- **WHEN** a dial reads 0.01 and an image of this dial with 9.99 that looks the same is kept
- **THEN** the image is a duplicate

#### Scenario: Another dial
- **WHEN** another dial has an image that looks the same
- **THEN** the image is kept

#### Scenario: Rolling digit
- **WHEN** a digit has moved by 5 % of the image height since the kept images
- **THEN** the image is kept, also if it is read as the same digit

#### Scenario: Filter switched off
- **WHEN** `dedup_enabled` is false for the collection
- **THEN** every image is collected

### Requirement: Labelled images count for the filter
Images SHALL be compared with waiting and with labelled ones, also after a restart. An image that was labelled or deleted while the service runs SHALL NOT be collected again in the same state.

#### Scenario: Labelled a minute ago
- **WHEN** the user labels an image and the meter stands still
- **THEN** the next reading does not collect the same view again

#### Scenario: After a restart
- **WHEN** the service restarts and the meter shows a state of which a labelled image exists
- **THEN** no image of it is collected

### Requirement: Waiting images are deleted only on request
Starting the service MUST NOT delete training images. The user SHALL be able to delete duplicates of waiting images, by the same rule that the collection uses.

#### Scenario: Restart
- **WHEN** the service restarts with collected images
- **THEN** all of them are still there

#### Scenario: Request after collecting
- **WHEN** the user deletes the duplicates of images that the collection kept
- **THEN** none of these images is deleted as a duplicate of another waiting one

#### Scenario: Thousands of images
- **WHEN** the user starts the search among several thousand images
- **THEN** pages and readings go on during the search

### Requirement: Labelled duplicates
Pruning labelled images SHALL propose only images that look the same as another one of the same class that stays, and SHALL keep each class at the median class size or above.

#### Scenario: Different dial positions in one class
- **WHEN** a class holds images of two dials with different prints
- **THEN** none of them is proposed because of the other

### Requirement: Space on the disk
The collection SHALL stop while less than 2 GB is free where the training images are, and go on by itself when there is space again. The Label page SHALL say so while it is stopped, and the log SHALL say it once.

#### Scenario: Little space
- **WHEN** less than 2 GB is free and a reading runs
- **THEN** no image is collected, the reading is published as usual, and the Label page names the reason

#### Scenario: Space again
- **WHEN** space was freed
- **THEN** the next reading collects again and the message is gone

#### Scenario: Uncertain images
- **WHEN** less than 2 GB is free and a position is read with low confidence
- **THEN** its image is saved as before

### Requirement: Collecting stays quick
The time that the collection adds to a reading SHALL NOT grow noticeably with the number of training images.

#### Scenario: Many images
- **WHEN** 20,000 images wait and a reading of seven positions is collected
- **THEN** comparing them takes less than 0.2 seconds

#### Scenario: Slow disk after a start
- **WHEN** the stored images are not all known yet
- **THEN** the next reading is held up by one second at most, nothing is collected until they are, and uncertain images are saved

### Requirement: Exact dial values
A collected dial image SHALL keep the exact reading if there is one. Training and benchmark of a regression model SHALL use it as long as it belongs to the class under which the image is labelled. Classification SHALL use the class, whose value is cut off to a tenth.

#### Scenario: Suggested value accepted
- **WHEN** a dial was read as 3.47 and the user accepts the suggestion
- **THEN** the page has suggested 3.4, the image is in class 3.4, and regression trains with 3.47

#### Scenario: Fine steps
- **WHEN** a classification model with steps of 0.1 is trained with images of class 2.9
- **THEN** they train the class 2.9

#### Scenario: Close to the next number
- **WHEN** a dial was read as 2.97 and the user accepts the suggestion
- **THEN** a classification model with ten classes trains it as 2

#### Scenario: Corrected value
- **WHEN** a dial was read as 3.47 and the user labels it 5.2
- **THEN** every kind of training uses 5.2

#### Scenario: Validation images
- **WHEN** every image of a class has another exact value
- **THEN** the class still gives images to training and to validation
