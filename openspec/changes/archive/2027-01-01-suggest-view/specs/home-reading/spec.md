# Spec Delta

## ADDED Requirements

### Requirement: Regions to check are named
While regions have to be checked after a changed correction of the picture, Home SHALL show a note that says so and links to the ROI page. The note SHALL change neither the status, nor the health result, nor a reading, nor anything sent to Home Assistant.

#### Scenario: Correction saved, regions not checked
- **WHEN** a correction was saved, the regions could not be moved along, and the owner leaves the page
- **THEN** Home says that the boxes may not fit the image and links to the ROI page

#### Scenario: All regions saved again
- **WHEN** the owner has saved the last of these regions
- **THEN** the note disappears

#### Scenario: Regions moved along
- **WHEN** a correction was saved and the regions were moved along with the picture
- **THEN** there is no such note
