# Spec Delta

## ADDED Requirements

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
