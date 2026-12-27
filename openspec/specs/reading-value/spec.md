# reading-value Specification

## Purpose

Defines how a meter value is formed from digits and dials, when it is accepted, how a wrong baseline is corrected and what Home Assistant gets, so that a value is right or visibly refused.

## Requirements

### Requirement: Home Assistant gets the accepted value
The published water usage SHALL be the last accepted value, except while a small excess is held. A value entered by hand SHALL always be published at once. A refused reading and a value that waits for a confirmation SHALL NOT change the published value.

#### Scenario: Large correction downwards
- **WHEN** 13.3400 was accepted by mistake and the baseline is then corrected to 12.3400
- **THEN** Home Assistant gets 12.3400

#### Scenario: Lower value entered by hand
- **WHEN** 12.4400 is published and the owner enters 12.3400
- **THEN** Home Assistant gets 12.3400 at once

#### Scenario: Update of an install with a held value
- **WHEN** the version before held 13.4400 in Home Assistant while 12.3400 was accepted
- **THEN** the first accepted reading after the update publishes the accepted value

### Requirement: A small excess is held
If the accepted value is lower than the published one by no more than the limit per reading, the published value SHALL stay until the accepted one reaches it. The status SHALL name both values, and the raw sensor SHALL carry the unrounded accepted reading. A larger excess SHALL be corrected downwards.

#### Scenario: Small excess
- **WHEN** 12.4400 was accepted by mistake and the baseline is then corrected to 12.3400
- **THEN** Home Assistant keeps 12.4400, the raw sensor gets 12.3400, and the status names both values

#### Scenario: End of a hold
- **WHEN** 12.4400 is held and the accepted value then reaches 12.4500
- **THEN** Home Assistant gets 12.4500 and the status no longer names a difference

#### Scenario: Reverse flow
- **WHEN** the meter runs back from 12.3500 to 12.3000 and stays there
- **THEN** 12.3000 is accepted after the usual number of agreeing readings, and Home Assistant keeps 12.3500

### Requirement: Long-term statistics stay right
A correction SHALL count in the long-term statistics of Home Assistant as its difference. A rollover of the meter SHALL be recognised as consumption and announced as a new meter cycle. After a reset, a first value below 90 % of the last published one SHALL be announced as a new meter cycle, and a higher one SHALL NOT.

#### Scenario: Rollover
- **WHEN** a meter with three digits goes from 999.9000 to 0.0100
- **THEN** the reading is accepted, 0.0100 is published with a new cycle, and the statistics grow by no more than the water used

#### Scenario: Rollover, then restart
- **WHEN** the service restarts after a rollover
- **THEN** no further cycle is announced

#### Scenario: Correction
- **WHEN** the published value falls from 18.5000 to 13.5000 without a reset
- **THEN** no new cycle is announced and the statistics fall by 5

#### Scenario: Correction of the first digit
- **WHEN** 712.5000 was published by mistake on a meter with three digits and is corrected to 112.5000, by hand or by the readings
- **THEN** no new cycle is announced and the statistics fall by 600

#### Scenario: Rollover during a downtime
- **WHEN** 890.5000 was accepted, the service was down for weeks, and the meter now shows 5.3000
- **THEN** a new cycle is announced as soon as the reading is accepted

#### Scenario: New meter
- **WHEN** the owner resets the value and the new meter shows 0.3000 after 512.0000
- **THEN** a new cycle is announced

#### Scenario: Reset without a new meter
- **WHEN** the owner resets the value and the next reading is close to the one before
- **THEN** no new cycle is announced

### Requirement: Doubtful steps need three readings
A step up SHALL be doubtful if its flow since the last accepted reading is above the hourly limit, or if it is a multiple of 0.1 m³ while all finer dials stand still. A doubtful step SHALL be accepted only when three readings in a row agree. Until then the accepted value stays, and the status names the waiting value. If the limits per reading and per hour are switched off, no step is doubtful.

#### Scenario: First dial misread once
- **WHEN** no water flows and the first dial is read one tenth too far in one frame
- **THEN** the accepted and the published value do not change

#### Scenario: Real fast flow
- **WHEN** three readings in a row show a flow above the limit and fit each other
- **THEN** the third one is accepted with a warning

#### Scenario: Normal use
- **WHEN** the value rises by 0.0200 within five minutes
- **THEN** it is accepted at once

### Requirement: A waiting step is no fault
A waiting step SHALL NOT count as a rejection, SHALL NOT be a problem by itself and SHALL NOT ask for a confirmation. Any other reading SHALL end the wait.

#### Scenario: Status while a step waits
- **WHEN** a doubtful step waits for its third reading
- **THEN** the status needs a look but is no fault, the problem sensor stays off, and the number of rejections does not change

#### Scenario: Unreadable frame during a wait
- **WHEN** two readings of a doubtful step agree and the next frame cannot be resolved
- **THEN** three more agreeing readings are needed

#### Scenario: Readings that never agree
- **WHEN** the first dial is read differently in every frame, so that every step waits
- **THEN** the accepted value stays, and the health result becomes a problem after the usual age limit

### Requirement: Only clear digits count
A digit SHALL count as read only if the model clearly prefers it to every other digit; the possibility "between two digits" does not make it unclear. An unclear digit SHALL be treated like a wheel between two digits. It SHALL NOT move the baseline.

#### Scenario: Digit misread with low confidence for hours
- **WHEN** the meter stands at 13.5000 and the last digit is read as 8 with other digits almost as likely, for eight hours
- **THEN** 13.5000 stays the accepted value

#### Scenario: Digit blurred by a turning wheel
- **WHEN** the model gives 3 a probability of 0.41, "between two digits" 0.58 and all other digits together 0.01
- **THEN** the digit counts as 3

### Requirement: The whole number comes from the dials in normal operation
While the time since the last accepted reading is too short for another whole m³, the integer SHALL follow from the previous value and the dials. A wheel that turns early or late, or cannot be read, SHALL NOT change it. This SHALL hold in both directions across a whole m³.

#### Scenario: Standstill at a whole number
- **WHEN** 13.0000 was accepted, the last wheel stands between 2 and 3, and the dials then read 0.9999
- **THEN** the value is 12.9999 or stays 13.0000, never 13.9999

#### Scenario: Wheel turns early
- **WHEN** 12.9000 was accepted five minutes ago, the digits show 013 and the dials 0.9500
- **THEN** the value is 12.9500

### Requirement: No guess after a long gap
When more than one whole number is possible for the time since the last accepted reading, the shown digits SHALL decide if they are clear and the last wheel cannot be turning. Otherwise the reading SHALL be refused, with a reason that names the digit. The service SHALL recover without user action once the digits are clear.

#### Scenario: About one m³ during a downtime
- **WHEN** 12.9000 was accepted five days ago, and the meter now shows 013 with the dials at 0.9500
- **THEN** neither 12.9500 nor 13.9500 is published, and the reason says that both are possible

#### Scenario: Wheel between two digits after a downtime
- **WHEN** 12.3000 was accepted three weeks ago and the last wheel of a meter at 17.9500 stands between two digits
- **THEN** the readings are refused, and the health result becomes a problem after the usual number of rejections

#### Scenario: Recovery
- **WHEN** the same meter has moved on to 18.2000 and the digits are clear
- **THEN** 18.2000 is accepted after the usual number of agreeing readings

#### Scenario: Gap without use
- **WHEN** the dials stand exactly where they stood before the gap
- **THEN** the reading is accepted

### Requirement: The first value is certain
Without a previous value, a reading SHALL be accepted only if all digits are clear, the last wheel cannot be turning, and three such readings in a row agree. Until then nothing SHALL be published, and the status SHALL say that the meter value can be entered by hand, which ends the wait. Meters without dials and meters without digits are exempt from the check of the wheel. A missing first value SHALL become a problem by the limits that already exist.

#### Scenario: Black image
- **WHEN** there is no previous value and the camera delivers black images, whose digits have a confidence below 40 %
- **THEN** nothing is published, and the health result becomes a problem after the usual number of rejections

#### Scenario: One wrong first reading
- **WHEN** one digit of the first reading is wrong although it is clear, and the next three readings are right and agree
- **THEN** only the right value is published

#### Scenario: Install while the wheel turns
- **WHEN** the first readings show 013 with the dials at 0.9500
- **THEN** nothing is published and the message asks for the meter value

#### Scenario: Install at rest
- **WHEN** an own digit model is active and three readings show the same clear digits with the dials at 0.3400
- **THEN** the third one is accepted

#### Scenario: Value entered by hand
- **WHEN** the owner enters the meter value while the first value is awaited
- **THEN** it is accepted at once and the next reading is checked against it

#### Scenario: One-shot mode
- **WHEN** the one-shot mode reads the same images as before the update
- **THEN** its output and exit code are unchanged

### Requirement: A start model gives no first value
If the active digit model is a start model that comes with the app, no reading SHALL give the first value: it SHALL be entered by hand, and Home SHALL say so and offer it. After that the readings count again.

#### Scenario: Start model that repeats its mistake
- **WHEN** a start model reads a meter at 33.333 as 88.333 in every reading
- **THEN** nothing is published, Home says that the value has to be entered, and the problem sensor turns on after the usual limits

#### Scenario: Value entered with a start model
- **WHEN** a start model is active and the owner enters 33.333
- **THEN** it counts at once, and the next readings are checked against it

#### Scenario: Update of an install on a start model
- **WHEN** an install with a stored value and an active start model is updated
- **THEN** the value stays, normal readings go on, and no new problem is reported

### Requirement: A lost meter value is reported
If the stored meter value cannot be read, the health result SHALL be a problem at once, and SHALL say that the value was lost and can be entered by hand. The damaged file SHALL be kept aside. The problem SHALL survive a restart and end with the next accepted value or with a reset. A missing file SHALL count as a first start.

#### Scenario: Damaged file
- **WHEN** the state file is cut off, empty, not JSON, or holds no usable number as the value
- **THEN** the problem sensor is on from the start, with the lost value as the reason

#### Scenario: Restart before a new value
- **WHEN** the service restarts while the first value after the damage is awaited
- **THEN** the problem is still reported

#### Scenario: Only a side value is damaged
- **WHEN** the meter value is readable but the time of the reading is not
- **THEN** the value is kept, and the next reading is treated like one after a long gap

#### Scenario: First start
- **WHEN** there is no state file
- **THEN** no lost value is reported

### Requirement: A wrong baseline is corrected
The accepted value SHALL move to a lower value, or to a higher one beyond the limit per reading, only after the configured number of agreeing readings. A move up SHALL also fit the hourly limit over the time since the last accepted reading, and SHALL take the lowest value of the run. A reading that could not be resolved SHALL neither support nor end the run. The setting 0 SHALL switch these moves off.

#### Scenario: Higher after a downtime
- **WHEN** six readings from 14.5000 to 14.5050 follow 12.3000 after two days
- **THEN** 14.5000 is accepted

#### Scenario: Unreadable frame in between
- **WHEN** a frame that cannot be resolved lies between agreeing readings
- **THEN** the agreeing readings before it still count

### Requirement: Dial confidence says how sure the reading is
The confidence of a dial SHALL NOT depend on where the needle points. This SHALL also hold for regression models trained with earlier versions, without retraining. For the confirmation flow, a single position with low confidence SHALL NOT be enough for a question; the configured number of positions decides.

#### Scenario: Stable reading in the middle of the dial
- **WHEN** a regression model reads 5.0 and gives nearly the same result for slightly shifted copies of the image
- **THEN** the confidence is high

#### Scenario: Unstable reading
- **WHEN** the result changes by half a unit between slightly shifted copies
- **THEN** the confidence is below the default threshold

#### Scenario: Across zero
- **WHEN** the copies give 9.9 and 0.0
- **THEN** they count as 0.1 apart

### Requirement: Start models do not move the value by a digit
While a start model that comes with the app reads the digits of a meter with dials, no number of agreeing readings SHALL move the last value by 0.5 m³ or more in either direction, whatever the limits in the config are. Refused readings SHALL become a problem by the limits that already exist. With an own model nothing SHALL change.

#### Scenario: Same misreading for two days
- **WHEN** 33.333 was entered and a digit is misread in the same way for two days, one too low, too high, or in the tens
- **THEN** 33.333 stays and the problem sensor is on

#### Scenario: Meter without dials
- **WHEN** a start model reads a meter without dials
- **THEN** one unit up counts by the usual rules, and every other step is refused

#### Scenario: Water flows meanwhile
- **WHEN** a digit is read one too low while 0.8 m³ flow
- **THEN** the last value stays, although the readings come close to it

#### Scenario: Normal use and small corrections
- **WHEN** water flows normally, or a first dial that was misread by 0.1 m³ is right again after a few minutes
- **THEN** the readings count as with an own model

#### Scenario: Single mistake
- **WHEN** one reading is refused because of a misread digit and the next one is right
- **THEN** the next one counts

#### Scenario: More use during a downtime
- **WHEN** 0.8 m³ flowed while the app was off
- **THEN** the readings are refused until the value is entered, and count again afterwards

### Requirement: Low readings of a start model are doubted
While a start model reads the digits, readings that go on from one that was 0.5 m³ or more too low SHALL stay refused, also when they come close to the last value or pass it. A smaller fall SHALL only move the value if too little water can have flowed since then for a digit that is one too low.

#### Scenario: Reading passes the last value
- **WHEN** a digit is read one too low, and the use lifts the readings from 33.25 over the last value 33.95
- **THEN** 33.95 stays

#### Scenario: Restart during the misreading
- **WHEN** the app restarts while the readings are 0.35 m³ below a value that is hours old
- **THEN** the value stays

### Requirement: A correction rests on the image only
With `correction.enabled`, only a dial that was read unsurely and contradicts the dial before it in the same image SHALL be corrected, and only to an alternative that fits. The last value and the expected flow SHALL NOT be a reason. Digits, the first dial and dials after one that was read in steps of 0.5 or more SHALL NOT be corrected. Settings of earlier versions SHALL stay valid.

#### Scenario: Last value too high
- **WHEN** the last value is 1 m³ or 0.1 m³ too high, and all or some of the right readings are unsure at the position in question
- **THEN** every reading is treated as with the correction off, and the wrong value is left or reported as soon

#### Scenario: Unsure but right readings
- **WHEN** the last value is right, and right readings are unsure at any position
- **THEN** the published values are the same as with the correction off

#### Scenario: Needle read from the wrong end
- **WHEN** the first dial surely stands at 3.2, and the second is unsure between 7.0 and 2.0
- **THEN** 2.0 is used, and Home says so

#### Scenario: Old settings
- **WHEN** the config contains `min_signal_agreement` and `rate_tolerance_factor`
- **THEN** it is valid, and they have no effect
