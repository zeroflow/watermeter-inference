## ADDED Requirements

### Requirement: The way out stands beside the status
If the leading finding needs an action that the app offers, the status SHALL show its button beside one sentence that says what is wrong. The page SHALL have at most one main action. The button SHALL be visible without scrolling at 1280 x 800 and 360 x 740 pixels.

#### Scenario: Wrong stored value
- **WHEN** the camera reads 56.2000, 57.2000 is stored and the reading is rejected
- **THEN** the status starts with both values, and the main button beside it opens the correction

#### Scenario: Setup not finished
- **WHEN** no regions are drawn yet
- **THEN** the button leads to the setup, not to the value

### Requirement: The value is entered on Home
Without a value, or after a rejected reading, Home SHALL offer to enter the value. The dialog SHALL show the images of the last reading with the recognised values and SHALL ask to compare every digit. The field SHALL start with the last complete reading if it was rejected, otherwise with the stored value, otherwise empty.

#### Scenario: Start model with a wrong digit
- **WHEN** a start model reads 171.2340 on a meter at 71.2340
- **THEN** the field contains 171.2340, the dialog asks to compare every digit, warns about the start model, and changes nothing before it is saved

#### Scenario: No complete reading
- **WHEN** the last image gave no complete reading and 12.3000 is stored
- **THEN** the field contains 12.3000

### Requirement: Saving in the dialog sets the value
The dialog SHALL name the stored value, and SHALL warn beside the field while a start model is active. Saving SHALL set the value without a further question. Point and comma SHALL both count as decimal separator.

#### Scenario: Value saved
- **WHEN** the owner types 71,2340 and saves
- **THEN** it counts at once, and Home says that it was set by hand

### Requirement: A refresh does not disturb the owner
A refresh of Home SHALL change neither typed text, the focus, an open dialog, opened details nor the scroll position. A newer reading SHALL NOT change the content of an open dialog.

#### Scenario: Slow typing
- **WHEN** the owner types the value while Home refreshes several times and a new reading arrives
- **THEN** the text and the focus stay

### Requirement: Nothing is said twice
The status SHALL use words for the owner, not those of the log. A rejection SHALL be reported once, and the same advice SHALL be given once. While no reading counts, findings about single positions SHALL be listed as details that can be opened, without advice of their own.

#### Scenario: One rejection, one report
- **WHEN** the last 206 readings were rejected for the same reason and the health result is a problem because of that
- **THEN** the status names the rejection once, with the number of readings, and lists no second entry about it

#### Scenario: No value yet
- **WHEN** there is no value, two dials do not match and two digits are uncertain
- **THEN** the status asks for the value, and the four findings are in the details

## MODIFIED Requirements

### Requirement: Findings are explained
Each finding SHALL say what is unusual, whether the shown value counts and what the user can do. Findings about a position SHALL name it with the read value and, if known, the expected one. If readings are refused because they do not fit the last value, the advice SHALL cover the case that the image is clear and the recognition misreads it: send the image to labelling, train a model and activate it. Entering the value SHALL only be the main action when it can end the refusal.

#### Scenario: Dials do not match
- **WHEN** A1 reads 1.44 and A2 reads 8.25
- **THEN** the status names both values and the value A1 should be near

#### Scenario: Rejected reading
- **WHEN** a reading is rejected
- **THEN** the status names the rejected value, the reason and the value that is kept

#### Scenario: Unknown finding
- **WHEN** a warning has no prepared explanation
- **THEN** its original text is shown instead of being dropped

#### Scenario: Clear digit misread after the value was entered
- **WHEN** the owner has entered 33.333 and D4, which shows a clear 3, is still read as 8
- **THEN** the status says that the recognition misreads the digit if its image is clear, names labelling and training, and does not say that entering the value ends it

#### Scenario: Digit between two values
- **WHEN** the last digit is turning and two values are possible after a gap
- **THEN** the status names both and says that it ends when the digit is clear or when the value is entered
