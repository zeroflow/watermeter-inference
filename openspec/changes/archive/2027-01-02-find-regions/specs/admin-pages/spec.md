# Spec Delta

## ADDED Requirements

### Requirement: The setup offers the search first
After the camera is set, the setup SHALL open the search for regions. It SHALL offer the steps by hand as the other way, and these SHALL work without the search. On an install that is set up, the search SHALL be available and SHALL NOT open by itself.

#### Scenario: Camera saved in the setup
- **WHEN** the camera was saved in the first setup
- **THEN** the step "Find regions" opens

#### Scenario: By hand
- **WHEN** the owner selects "Set up by hand"
- **THEN** the step "Lens and rotation" opens, and the steps follow as before

#### Scenario: Everything found and saved
- **WHEN** correction, markers, digits and dials were saved by the search
- **THEN** the setup goes on with MQTT

#### Scenario: Update of an install
- **WHEN** an install with saved regions is updated and the owner opens the ROI page
- **THEN** no step opens by itself
