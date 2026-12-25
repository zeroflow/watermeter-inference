# Spec Delta

## ADDED Requirements

### Requirement: Start models are marked where they are chosen
The model list SHALL mark every start model that comes with the app as only meant for collecting images. The page that ends the setup SHALL say, while a start model is active, that the value has to be entered by hand and that own images and models come next. With own models, the text about three agreeing readings SHALL stay.

#### Scenario: Model list
- **WHEN** the Training page lists a start model and a trained model
- **THEN** only the start model is marked, whether it is active or not

#### Scenario: End of the first setup
- **WHEN** the setup is finished with the start models
- **THEN** the page says that the value has to be entered, and why
