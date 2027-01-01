# calibrated-labels Specification

## Purpose

Turns archived camera images into labelled dial images with the help of the calibration, without work by hand, without hiding doubtful labels, and so that the owner can take all of it back.

## Requirements

### Requirement: Labelling on request
The owner SHALL be able to start a run that reads the calibrated dials in the archived camera images and saves them as labelled dial images. Without that request no image SHALL be labelled by the calibration.

#### Scenario: Run over the archive
- **WHEN** the dials are calibrated, the archive has images and the owner starts a run
- **THEN** labelled dial images are saved with their exact value and the class cut off to a tenth, and the page shows how many were added for each dial

#### Scenario: Large archive
- **WHEN** the archive holds 20,000 images
- **THEN** the run uses 2000 of them, spread over the whole time, and the page says so before the start

#### Scenario: Broken image
- **WHEN** an archived image is damaged, was deleted in the meantime or cannot be aligned
- **THEN** it is skipped and the run goes on

### Requirement: Doubtful readings are left out
A dial SHALL NOT be labelled from an image if it has no fitting calibration, shows too little needle colour, is read with low confidence, contradicts the next faster dial by more than 0.1, or cannot be compared because that dial cannot be read. The fastest dial SHALL be left out where the next slower one contradicts it.

#### Scenario: Contradiction
- **WHEN** a dial reads 3.70 and the next faster one 4.0
- **THEN** no image of the slower dial is saved from this frame

#### Scenario: Across zero
- **WHEN** a dial reads 3.98 and the next faster one 0.1
- **THEN** the dial counts as fitting, and its image is saved

#### Scenario: Region changed since the calibration
- **WHEN** the region of a dial was changed and the dial was not calibrated again
- **THEN** no image of this dial is saved

#### Scenario: Region changed, then calibrated
- **WHEN** the dials were calibrated again after the region was changed
- **THEN** images that were archived before the change are used, cut with the new region

### Requirement: A calibration that does not fit is named
If a dial contradicts the next faster one in more than half of at least 20 compared images of a run, the page SHALL name the dial and advise to calibrate again. The page SHALL also say that nobody checks the labels and that the fastest dial cannot be checked.

#### Scenario: Dial read wrongly in every image
- **WHEN** dial 1 contradicts dial 2 in 32 of 32 images
- **THEN** no image of dial 1 is added, and the page says that its calibration does not fit

### Requirement: Only different views
A run SHALL save a view only if no labelled image of the same dial with the same reading looks the same. Waiting images SHALL NOT prevent it, except those that were sent back from the labelled ones.

#### Scenario: Slow dial
- **WHEN** hundreds of archived images show a dial at the same position in the same light
- **THEN** one of them is saved

#### Scenario: Second run
- **WHEN** a second run uses the same images with the same calibration
- **THEN** it adds nothing

#### Scenario: Collection switched on
- **WHEN** the same view waits on the Label page
- **THEN** the run saves it as a labelled image all the same

### Requirement: Marked images
Images labelled by the calibration SHALL be recognisable, also after a restart or a restored backup. The page SHALL show how many there are, and the owner SHALL be able to delete all of them at once. Images that a person labelled MUST NOT be deleted by that or by a run.

#### Scenario: Delete all
- **WHEN** the owner deletes the images of the calibration
- **THEN** all of them are gone, and images labelled by hand, uploaded or generated are still there, also in the same class folder

#### Scenario: Corrected by hand
- **WHEN** the owner sends such an image back to labelling and labels it as 5.2
- **THEN** every kind of training uses 5.2, the image counts as labelled by hand, and a later run does not add the view with the old value

#### Scenario: Sent back, not yet labelled
- **WHEN** the owner sends such an image back to labelling and starts a run before labelling it
- **THEN** the run does not add this view again

### Requirement: New calibration
After a new calibration the page SHALL say how many images have values of an earlier one. The next run SHALL replace them. Until then they SHALL stay.

#### Scenario: Run after a new calibration
- **WHEN** 117 images come from an earlier calibration and a run starts
- **THEN** these are deleted, and the views in the archive are labelled with the new values

#### Scenario: Run without a result
- **WHEN** the run is refused, stopped before the first dial could be labelled, or can label no dial at all
- **THEN** no image is deleted

#### Scenario: Calibrated during the run
- **WHEN** a collection that was started before reaches its target and calibrates during the run
- **THEN** the run ends, says why, and labels nothing with the old calibration after that

### Requirement: Readings and trainings are not disturbed
A run SHALL give way to readings and be the only one. It SHALL be refused with a reason while a training, benchmark or calibration runs, or less than 2 GB is free. During a run, starting one of these SHALL be refused. Deleting SHALL be refused during a run, training or benchmark. A run that is stopped or fails SHALL keep what it saved and leave no incomplete image.

#### Scenario: Reading during a run
- **WHEN** a reading is due during a run
- **THEN** it is published on schedule, and the run continues after it

#### Scenario: Training is running
- **WHEN** the owner starts a run or deletes the images during a training
- **THEN** this is refused with the reason, and no file changes

#### Scenario: Training during a run
- **WHEN** the owner starts a training, a benchmark or a calibration during a run
- **THEN** it is refused with the reason, and the run goes on

#### Scenario: Disk full
- **WHEN** an image cannot be saved during a run
- **THEN** the run ends, the page names the reason, and no incomplete image is left

#### Scenario: Stopped
- **WHEN** the owner stops a run
- **THEN** it ends after the current image, and the images saved until then stay

#### Scenario: Page opened again
- **WHEN** the owner leaves the page during a run and comes back
- **THEN** the page shows the current progress

### Requirement: Only images since the last move
A run SHALL only use archived images that were taken since the camera has been in its present position. The page SHALL say how many are left out for this reason. If the camera is moved during a run, the run SHALL end and say why. Labelled images SHALL stay.

#### Scenario: Archive from before and after a move
- **WHEN** the archive holds 3000 images from before the move and 500 since, and the dials are calibrated again
- **THEN** a run uses the 500, and the page says that 3000 are left out

#### Scenario: No image since the move
- **WHEN** all archived images are from before the move
- **THEN** the run is refused with this reason, and no labelled image is deleted

#### Scenario: Moved during a run
- **WHEN** a new reference image shows a moved camera during a run
- **THEN** the run ends with the reason and keeps what it saved

#### Scenario: Camera never moved
- **WHEN** new reference images were taken but the camera was never moved
- **THEN** the whole archive is used
