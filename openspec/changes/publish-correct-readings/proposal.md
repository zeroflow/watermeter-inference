# Proposal

## Why

The production readiness review found eleven ways in which the published value is wrong while the health result says `ok`. One frame that is read too high stays in Home Assistant until the meter has caught up: replaying the archive, 868 of 875 frames had a wrong published value. After a downtime the value can be a whole m³ or more too low. Without a previous value anything is accepted: a black image was published as a reading. No spec says how a value is formed and accepted, so all tests pass.

## What Changes

- Home Assistant gets the accepted value. It falls only when it was too high by more than the limit per reading (0.15 m³); a smaller excess is held until the meter has caught up, and the status names it. A value entered by hand always applies at once.
- The water usage entity changes from `total_increasing` to `total`. A rollover of the meter and a new meter are announced with `last_reset`, so long-term statistics stay right.
- A doubtful step up is accepted only when three readings in a row agree.
- A digit counts as read only if the model clearly prefers it to every other digit.
- After a long gap, the whole m³ is taken over only if one value is possible. Otherwise the reading is refused with a reason, and the service recovers once the wheel can be read.
- The first value after an install or a reset needs clear digits, a last wheel that is not turning, and three readings that agree. Until then nothing is published, and the message asks for the meter value.
- A damaged state file is reported as a problem at once, and no longer looks like a first start.
- Regression dial models report how stable their result is, instead of where the needle points.
- The browser check of "connection lost" runs in CI.
- **BREAKING** for automations that rely on `water_usage` never falling, and for utility meters in Home Assistant (see Risks in design.md). Configuration and `/data` need no edits.

## Capabilities

### New Capabilities
- `reading-value`: how a meter value is formed from digits and dials, when it is accepted, how a wrong baseline is corrected, and what Home Assistant gets.

### Modified Capabilities

- `reading-health`: while a doubtful step waits, the age of the value counts from the first waiting reading.

`dashboard-health` keeps its requirements; it only gets an automated test.

## Assumptions

- **Home Assistant adds the difference when a `total` sensor falls, and also when a `total_increasing` sensor falls by less than 10 %.** Verified by running the loop of `homeassistant/components/sensor/recorder.py` (branch `dev`, October 2026) on invented series; table in design.md.
- **The wrong steps of 0.1 m³ come and go within one or two readings.** Verified on the archive: 21 in two dial modes, once two in a row.
- **A digit with low confidence competes with "between two digits", not with another digit.** Verified for the debug model: on 60 saved crops from December and 6 labelled ones the best digit was right. Unverified for other models.
- **The last wheel turns while the first dial stands at 9 or 0.** Verified for one meter in the log. Other meters: unverified; a wheel that turns earlier is handled in normal operation and is a remaining risk after a gap.
- **Households use less than a tenth of the peak flow over hours.** Unverified; it only decides when a gap counts as long.
- **Unusable images give no clear digit.** Verified for the pretrained and the debug model on black, white, grey and noise images: the best digit had at most 0.56 of all digits.
- **The GitHub runner has Chrome and Docker.** Verified in the readme of the image `ubuntu-26.04`, which `ubuntu-latest` stands for.

## Out of Scope

- R11 to R15 of the review, which go to the backlog.
- F2 to F9 of the reliability review, which get their own change. Where the rules here depend on them is listed in design.md.
- Meters that are read once an hour or less often. A step above `max_rate_per_reading` (0.15 m³) needs six readings to be accepted, whatever the time between them. With one reading a day the service is refusing almost everything today and still will. Goes to the backlog.
- New dial models, retraining, and the correction engine.

## Impact

- Code: `position_utils.py`, `plausibility.py`, `inference.py`, `watermeter_service.py`, `mqtt_publisher.py`, `persistence.py`, `meter_state.py`, `confirmation.py`, `health.py`, `reading_view.py`.
- State file: one new optional key, `last_reset`. A damaged file is kept as `state.json.damaged`. `published_value` now means the last value sent.
- Home Assistant: same entities and ids; `water_usage` and `water_usage_raw` get a `last_reset` template.
- CI: about one more minute in the Docker workflow, no new job.
- Docs: README, `backlog.md` (BL-33 and new items), config comments.
