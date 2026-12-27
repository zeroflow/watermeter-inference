## ADDED Requirements

### Requirement: The setup is no wait for a reading
Without an accepted reading, the time until an old reading is a problem SHALL count from the moment when readings became possible: the start, the end of the setup, or the switch to readings at a fixed interval, whichever came last.

#### Scenario: Long setup
- **WHEN** the setup takes 36 minutes and readings run every 5 minutes afterwards
- **THEN** no old reading is reported before 30 minutes have passed since the end of the setup

#### Scenario: Setting saved while waiting
- **WHEN** another setting is saved while no reading was accepted yet
- **THEN** the time goes on and does not start again
