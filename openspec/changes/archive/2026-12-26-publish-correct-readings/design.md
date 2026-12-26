# Design

## Context

See proposal.md for motivation. The rules of today come from `docs/plans/2026-10-04-reading-plausibility-cascade-design.md`. The dial cascade in it stays as it is; this change replaces the digit rules (part B2), the high-water mark (A3) and what happens to a step up.

F1 of the reliability review (any first value is accepted) has the same cause as R5 and the same lasting effect as R1, so D1, D5 and D9 treat them together.

Two things were found while planning:

- **R4 on real data is R3.** The log shows a value 4 m³ too low for hours. The digit was not misread. The wheel stood between two digits (NAN), and the carry rule filled in the digit of the stuck baseline. R4 itself holds only on invented data. No confident wrong digit was seen in the log.
- **The six readings of a re-anchor are not the weak point.** The weak point is what counts as a digit, and that a gap is not considered.

### What Home Assistant does with a falling value

The developer docs say a fall of a `total_increasing` sensor adds nothing. The recorder does something else. Its loop was run on invented series; the numbers are the change of the statistics sum:

| Published values | `total_increasing` (today) | `total` |
|---|---|---|
| 500, 500.1, 500 (error corrected) | +0.1, then −0.1: right | right |
| 0.5, 0.6, 0.5 (same, new meter) | +0.1, then **+0.5** | right |
| 13, 18, 13 (error of 5 corrected) | +5, then **+13** | right |
| 999.9, 0.01 (rollover) | +0.01: right | **−999.89**; right with a new `last_reset` |
| 512, 0.3 (new meter) | +0.3: right | **−511.7**; right with a new `last_reset` |

- `total_increasing`: a fall below 90 % is a new cycle and the whole new value is added. A smaller fall adds its negative difference and logs a warning that asks for a bug report.
- `total`: every difference is added. A changed `last_reset` starts a new cycle at 0.
- **`last_reset` sent for the first time on an existing sensor adds the whole meter value.** It must therefore be absent until the first real cycle.
- The energy dashboard uses the same sum, and accepts both classes. Its cost sensor compares `last_reset` for `total`. The MQTT integration ignores an empty `last_reset`, and allows the template only with `total`.
- A `utility_meter` ignores negative steps unless "net consumption" is on. It keeps a corrected error for its period.

## Goals / Non-Goals

**Goals:** few rules that can be told in one sentence each; every refusal has a reason and ends by itself where the image allows it; today's operation at rest and in use does not get worse.

**Non-Goals:** guessing better after a gap; making rare readings (hourly or less) work better.

## Decisions

### D1: Publish the accepted value and hold a small excess, as `total` with `last_reset`
Decision of the owner (2026-12-25): the value does not fall, except when it was far too high.

- An accepted value below the last published one by at most `max_rate_per_reading` (default 0.15 m³) does not lower it. The published value stays until the accepted one reaches it.
- A larger difference is a correction: the accepted value is published.
- A value entered by hand is always published, also a slightly lower one.
- A new cycle (below) takes precedence over the hold.

The limit separates the known errors: a dial misread is 0.1 m³, a wrong digit at least 1 m³. The difference is measured from the published value, so several small steps back add up and are followed in the end. The hold is not a second state: it follows from `published_value` and the accepted value, also after a restart. While it lasts, `water_usage_raw` carries the accepted value.

The unlimited clamp in `publish_to_mqtt` is replaced by this rule. The rule (`published_value.py`) runs once, when a value is accepted, confirmed, corrected or entered by hand, and the result is stored together with the accepted value. `publish_to_mqtt` only sends it. So a refused reading cannot change the published value, not even in the first message after an update, and a crash between storing and sending does not lose a new cycle. `allow_decrease` is gone; values entered by hand are marked where the rule is applied. The difference is rounded to the four decimals of the message before it is compared with the limit.

`water_usage` becomes `total`, with `last_reset_value_template: "{{ value_json.last_reset | default('', true) }}"`. A template with `or` would make Home Assistant log a warning for each message without the key. `water_usage_raw` is `total` already and gets the same template.

A new cycle is detected when the rule is applied, from the last published value:

- the accepted reading has passed the highest value of the meter (D4 knows this, because it counts on past the range),
- it falls from the last tenth of the meter's range (10 to the number of digits) by more than half of the range, or
- the owner has reset the value and the new one is below 90 % of the last published.

Then `last_reset` becomes the current time with its offset. It is stored and sent with every message from then on, never before the first cycle. Any other fall is a correction. The first rule also works for meters with dials only, whose range is 1, and for a rollover during a downtime, however large the fall is. The second one is for the cases where only the value is known: a rollover entered by hand, a meter without dials, and an install that is stuck at its maximum since a rollover.

Group 1 had only "falls by more than half of the range". Then 712 corrected to 112 counted as a rollover, and the statistics gained 112 instead of losing 600. "Ends near zero" is not required, because a stuck install can have gone on for a long time. **What remains:** a value from the last tenth that was wrong by more than half of the range, such as 912 corrected to 112, still counts as a rollover. The value alone cannot tell the two apart.

| Alternative | Why not |
|---|---|
| Keep the high-water mark without a limit and flag the difference | Simple and never negative, but the value stays wrong for days or, after a rollover, for good |
| Follow every fall | Always exact, but the owner does not want small falls in Home Assistant |
| `total_increasing` and allow a fall down to 90 % | No change in Home Assistant for most, but wrong for new meters and large errors, and logs warnings |
| `total` without `last_reset` | A rollover or a new meter subtracts the whole meter value |
| Hold back every value until it is certain | The value would always lag |

The finding "Home Assistant shows another value" stays for the time of a hold and names both values. The question that waits for a confirmation keeps its own text.

### D2: A doubtful step waits for two more readings
In `PlausibilityChecker.evaluate`, as part of `enable_rate_limit`, for steps within `max_rate_per_reading`. A step is doubtful if

- its flow is above `max_rate_per_hour`, or
- it is within `reverse_tolerance` of a multiple of 0.1 m³, and the meter has at least two dials.

It is accepted when three readings in a row agree: none falls by more than the tolerance, and none rises by more than `max_rate_per_reading`. Any other reading ends the wait, also one that cannot be resolved. A camera or alignment failure gives no reading and does not end it. The existing check of the average flow stays, and comes first: a flow that is refused anyway does not wait. The new finding is `step_waits`.

Settled during the implementation:

- **Steps add up.** With 1.6 m³ per hour and a reading every five minutes, the second reading is already more than `max_rate_per_reading` above the previous value. So each reading is compared with the one before it, and a reading that continues a wait is not checked against the previous value. The prototype refused these readings.
- **Once waiting, always three.** A reading that fits a wait counts for it, even if the step alone would no longer be doubtful after the longer time.
- **Steps up to `reverse_tolerance` are never doubtful.** Otherwise dial noise between two readings within seconds would wait.
- **Unclear digits** (meters without dials) do not support a wait, as they do not support a re-anchor.
- **A waiting reading ends the runs of the re-anchor,** because it is a readable reading that does not agree with them. `reanchor_after: 0` does not switch the wait off; `enable_rate_limit: false` does, because then every step is accepted.
- **Not a rejection.** The state is `waiting`, a new option of the status sensor. `consecutive_rejections` and the last rejected value stay as they are, the pipeline status is `OK`, and the raw sensor carries the waiting value.
- **Age limit.** The third reading comes a little later than three intervals after the last accepted one, which is exactly the age limit from 10 minutes between readings on. So while a step waits, the age counts from the first waiting reading since the last accepted value. Further waits do not move that time. A wait without an end, such as a dial that flips between two values, is therefore reported as `reading_too_old`, at most about one interval later than without a wait.
- **Restart.** The wait is not stored and starts again.

- **Alternatives:** the flow limit alone misses the error at a 5-minute interval (0.1 m³ is 1.2 m³/h); two readings instead of three let one of 20 errors of the archive through; holding every step delays normal use.
- **Not covered:** an error of 0.1 m³ while water flows, or in the third reading of a real fast flow. The re-anchor corrects the accepted value; the published one is held until the meter has caught up (D1).

### D3: What counts as a read digit
The digits classifier returns, besides class and confidence, the digit it has read or none. It takes the most likely class except NAN. This digit counts if its share of all digits, without NAN, is at least 0.8 and its own probability at least 0.1. Class, confidence, saved crops and warnings stay as they are.

| Alternative | Why not |
|---|---|
| Confidence of the class ≥ 0.8 | In the log the right digit reached it in 5 % of the readings of two days. In the replay the value then stays refused for almost three days after the gap instead of minutes |
| Require confidence only for a re-anchor | A second rule for the same question |
| Use the two most likely digits of a NAN wheel | A confident NAN leaves only noise for the rest |

Measured on all labelled digits of the archive (2,877 digits and 1,150 images of a wheel between two digits). The debug model was trained on many of them, so its numbers are an upper bound:

| | debug model | pretrained model |
|---|---|---|
| Digits that count as read | 2,865 (99.6 %), 1 of them wrong | 1,569 (55 %), 673 of them wrong |
| For comparison: confidence of the class ≥ 0.8 | 2,700 (93.8 %), 1 wrong | 1,569, 673 wrong |
| Wheels between two digits that count as a digit | 20 (1.7 %) | 538 (47 %) |

The rule gains the digits that a turning wheel blurs, at no cost in errors. It does not help against the pretrained model, which was trained on synthetic images only, never says NAN here and is wrong with high confidence. The README already warns not to trust its readings.

A prediction without this field (a corrected one, or a test) counts with a confidence of at least 0.8, or below that if `inference.confidence_threshold` is lower. Meters without dials keep today's digit rule, but an unclear digit does not count for a re-anchor.

### D4: One function decides the whole number
`resolve_digits` is replaced. It takes the read digits (none is a wildcard), the dial fraction `f`, the previous value and the time since then. A whole number `k` *fits* if the digits show `k`, or `k+1` with `f ≥ 0.8`, or `k−1` with `f < 0.2` (`ROLL_WINDOW`, unchanged). Digits are compared modulo the range, so 999 to 000 is an ordinary step.

`possible_use = max(max_rate_per_reading, max_rate_per_hour / 10 × hours)`: with the defaults 0.15 m³ per reading and 3.6 m³ per day. Another whole m³ is thus possible after about six hours.

1. If nothing has moved (within `reverse_tolerance`) and the digits fit, the value is the same.
2. Collect every `k` that fits and lies between the previous value and `possible_use` above it. The number just below the previous value also counts if it fits and the step back is at most `max_rate_per_reading`: the previous value may have been a little too high.
3. **One:** take it.
4. **Several:** if all digits are read and `f` lies between 0.1 and 0.9, take the number they show. Otherwise refuse, reason `digit_ambiguous`.
5. **None:** take the next one above the previous value if it fits. The plausibility check judges it.
6. **Still none:** the digits as shown, if all are read and `f` lies between 0.1 and 0.9. Otherwise refuse, reason `digit_contradicts`.

A value at or above the range is reduced by it, and the reading is marked as a rollover for the plausibility check and D1. A step back across zero stops at 0. A meter with dials only takes the first candidate that is not a step back, because it cannot show more.

The first plan looked at the number below only if no other one was possible. After a gap, a step back of 0.05 with the wheel between two digits would then have been read as almost 1 m³ of use.

The rules are in `whole_number.py`. Tested for every hundredth, 1 to 4 dials, wheels that turn early, exactly or late, and also across 999: with 5 minutes since the last reading every result is right and none is refused; after 5 hours and 5 days it is right or refused.

**Limit of rule 1:** dials that stand where they stood count as no use, also after a gap in which exactly 1 or 2 m³ were used and the wheel cannot be read. With four dials that is very unlikely. With a single dial it happens in about one of ten such gaps.

The time is unknown without a stored time, or if that lies in the future (wrong clock). It then counts as one day.

- **R7:** a wheel that rests between two digits after a gap stays refused and reported. The image does not say which of several values is right. What changes: it recovers when the wheel is clear, and unresolved frames no longer clear the run of agreeing readings.
- **Alternative: accept the lowest candidate and flag it.** The value would follow the use, but could be wrong by 1 m³ or more and jump later, and it needs a new state "accepted, but uncertain" everywhere. Rejected; the owner can enter the value at any time.
- **Alternative: `max_rate_per_hour` without the tenth.** An hourly reading would then be refused at every turn of the wheel.
- **Alternative: learn whether the wheel turns early or late.** Best result, but new stored state that can itself be wrong.

### D5: First value
Without a previous value, `calculate_total` works as today, so the one-shot mode and the correction engine do not change. The service adds two checks for the first value after a start, a reset or a loss:

- **Is it readable?** If the meter has digits and dials: every digit is clear (D3) and not NAN, and `f` lies between 0.1 and 0.9. Meters with digits only need clear digits. Finding: `first_value_unclear`.
- **Does it repeat?** The first value is always a doubtful step (D2): three readings in a row must agree. Finding: `step_waits`, with a text for the case without a previous value.

Both findings give the hint to enter the value on the Config page. About one install in five starts while the wheel may be turning. The confirmation flow, if switched on, comes after both checks.

Both checks are needed. Unusable images fail the first one: on black, white, grey and noise images the best digit had 0.18 to 0.56 of all digits, where 0.8 is needed. A single clear misread, or a first dial read 0.1 m³ too far, only fails the second. The sequences "20 black images, then good ones" and "one clear misread, then good ones" were run on a prototype; only the right value was published.

| Alternative | Why not |
|---|---|
| Accept and correct later | Home Assistant would now follow the correction (D1), but the statistics get a wrong step of up to the whole range right at the start |
| Require a minimum confidence of all positions, dials too | OpenCV dials reach 0.8 at all positions in 17 of 875 archived frames; such an install would never start |
| Always ask for the value | Safe, but a new step in every setup |

Settled during the implementation:

- **The rule is in `PlausibilityChecker`** (`_first_value`), not in the service, next to the wait it uses. `calculate_total` returns the positions of the digits that do not count as read (`unread`, instead of `clear`), so that the finding names the digit.
- **No setting switches it off,** neither `enable_rate_limit` nor `reanchor_after`.
- **An unclear reading is a rejection** and ends the wait. So a black image becomes `rejected_repeatedly` after 10 readings; readings that never agree become `reading_too_old`. In both cases Home gives the hint to enter the value, instead of the general one.
- **Declined or not confirmed:** three readings are needed again.

**Limit:** a meter with dials only has no digit to judge. An unusable image that gives the same dials three times is accepted there.

### D6: Confidence of regression dial models
`Regressor` runs the image and four copies shifted by 3 % of its size (left, right, up, down). Confidence is 1 minus the largest circular distance to the first result, at least 0, from unrounded values. The result itself stays the one of the original image.

Measured with the model that the debug instance has configured (RepVGG-B0), on all 3500 dial images of the archive, against the calibrated reading:

| | before | shifted copies |
|---|---|---|
| Dials below the threshold of 0.8 | 70 % | 19 % |
| Readings with such a dial | 100 % | 60 % |
| Readings with two or more | 99.8 % | 13 % |
| Errors above 0.5 units that are flagged | position only | 85 of 90 |

The first version of this table (12 %, 42 %, 7 %, 26 of 27 on 700 images) came from a prototype that compared values rounded to one decimal. On the same 700 images unrounded values give 18 %, 59 % and 13 %, and also 26 of 27. Rounding only moves the limit from 0.2 to about 0.25 units.

The other two regression models found there: RepVGG-A0 75 % → 9 % of the dials, two or more in 3 % of the readings, 60 of 62 errors flagged. ResNet18 reads this meter badly (730 errors) and says so: 75 % → 65 % of the dials, 91 % of the readings, 686 of 730. No reading of any of the three models changed (10500 compared).

- **Shift:** on the scaled model input, so files, bytes and all four predict methods share one step. Shifting the image before scaling gave the same result (18.0 % against 18.1 %).
- **Cost:** four more runs per dial, 16 per reading, in the reading thread. Median for the four dials of one reading, i5-12600H, OpenVINO on the CPU:

| Model | 4 cores | 2 cores with 4 threads |
|---|---|---|
| ResNet18, 128 px (fastest) | 28 → 122 ms | 44 → 203 ms |
| RepVGG-A0, 224 px | 64 → 294 ms | 93 → 445 ms |
| RepVGG-B0, 224 px (slowest) | 140 → 634 ms | 192 → 933 ms |

- **One batch instead of single runs:** 3 % faster at most (135 against 139 ms per dial), and the ResNet18 model has a fixed batch size of 1. Not used.
- **Other users of the confidence:** the mislabel scan reads each image once and runs the copies only for the images it reports. The benchmark of a regression model reports no confidence any more: it was the position of the needle, no page shows it, and the right one would take five times as long.
- **Alternatives:** agreement with the finer dial (finds errors clearly worse, and the last dial has none); a constant 1 (no signal at all); training on uncertainty (needs retraining).
- **Confirmation:** `min_warnings` no longer counts `low_confidence` findings. `min_low_confidence_positions` exists for them, and is never reached today because one warning is enough.

### D7: What the state file holds
`published_value` keeps its name and becomes the last value sent. `last_reset` is new and optional. A reset clears value, time and history but keeps these two, because Home Assistant still has them. That the owner has reset is known from `previous_value` being null while `published_value` is set. A confirmed, corrected or manual value goes through the same rule. Without a published value and a cycle, a reset still deletes the file.

### D8: Browser test in CI
The existing `scripts/dashboard_health_check.py` runs in `docker.yml` after the smoke test, against the image that was just built. It took 34 s locally. The runner has Chrome and Docker; Playwright is installed with `uv` or `pip` in a pinned version and downloads no browser. A failure stops the image from being pushed. The script gets the case that `/health` answers while the refresh of Home fails.

Alternatives: a simulated page in Node costs no time and runs in the unit tests, but does not see that the old status is hidden, which is done in CSS. A browser job of its own would build the image again.

### D9: Damaged state file
`StateStore` tells a missing file from a damaged one. Damaged means: not a JSON object, or `previous_value` is neither null nor a finite number of at least 0. The file is renamed to `state.json.damaged`, replacing an older copy, and logged as an error. An unusable time, `published_value`, `last_reset` or history alone is ignored; the value is kept.

The copy is also the marker, so the problem survives a restart without new state: as long as it exists, the value is lost. The first stored value and a reset delete it. If the file cannot be renamed, the marker lives in memory.

`HealthSnapshot` gets `value_lost`, reason `value_lost`. It ranks below setup, camera address and a failed pipeline, and above rejections. It needs no waiting time: Home Assistant still shows the retained value from before.

After the loss, `published_value` is unknown, so the first value is sent without a new cycle. That is right for the same meter. Without `last_reset` in the messages Home Assistant keeps counting; checked with the recorder loop.

Settled during the implementation:

- **A file that cannot be opened** (no permission, I/O error) is reported as lost too, but not moved: it can be fine, and the next start may read it.
- **A copy next to a readable `state.json` is no loss.** An older version can have stored a value in the meantime. The copy goes with the next stored value.
- **A declined first value** does not end the loss, because nothing was stored.
- **A stored time with an offset** counts as unusable, because the service only writes local times without one.
- **An unknown time counts as one day** for the run upwards too, as in D4. Before, a value without a time could never move up by more than `max_rate_per_reading`.

Alternatives: a second copy of the state to restore from (writes twice, and may bring back an old value unnoticed); reading the retained message back from the broker (depends on the broker, and trusts a value that may be another instance's).

### D10: What this relies on from the other change
F2 to F9 of the reliability review are planned separately. The rules here are only as good as:

- **F2, alignment that switches itself off:** crops from the wrong place can show clear but wrong digits three times in a row. D5 cannot notice that.
- **F3, a camera that repeats an image:** "three readings agree" is worth nothing if they are the same picture. If F3 detects repeats, repeated images must not count for D2, D5 and the re-anchor. Until then a repeated image counts.
- **F4, a state that cannot be stored:** `published_value` and `last_reset` are lost at a restart. After a rollover this could announce a second cycle.
- **F8, a wrong clock:** D4 treats a time in the future as a gap of one day.

Both changes touch `health.py`, `persistence.py` and `watermeter_service.py`. Here that is one snapshot field and one reason, the state file's `load`, `save` and `clear`, and the publish and accept steps. They should not be implemented at the same time.

## Measured effect

Measured with a published value that follows every fall. With the hold of D1, errors of 0.1 m³ stay visible in the published value until the meter has caught up; task 7.2 measures accepted and published value separately.

Archive of 875 frames, 15 hours, 0.06 m³ of use, one frame per minute:

| Dials | Refused or waiting | Longest wait | Frames with a wrong published value (over 0.015 m³) |
|---|---|---|---|
| calibrated | 5 → 1 | 5 → 1 readings | 868 → 0 |
| model | 112 → 55, plus 20 waiting steps counted in it | 5 → 5 readings | 870 → 0 |
| opencv | 0 → 0 | 0 → 0 | 0 → 0 |

Every fifth frame, model mode: 37 → 22 refused, 174 → 10 of 175 wrong.

Debug log, 18 days with a gap of 38 days before it, as far as it can be replayed (dials of unresolved readings were not logged): the value was about 4 m³ too low for 7 hours, 1.6 of them without a problem reported. With the new rules the right value is accepted after the first agreeing readings. This assumes that a wheel read as NAN with less than 0.8 still shows its digit, as it did on all saved crops of those days.

Invented household (0.45 m³ a day, misreads in 1.4 % of the readings, four kinds of wheel):

| | Refused | Off by more than 0.5 m³ without a problem reported |
|---|---|---|
| every minute, normal | 3.0–3.8 % → 0.4 % | 0–40 % → 0 % |
| every 5 minutes, normal | 3.3–3.4 % → 0.6 % | 0–11 % → 0.01 % |
| every 5 minutes, with gaps of 2 h to 10 days | 3.4–3.7 % → 0.9–1.9 % | 0.5–14 % → 0.07–0.22 % |
| every hour, normal | 11.2–11.4 % → 11.9–12.0 % | 2.0–2.4 % → 1.8–2.0 % |

After a gap the longest refusal was 21 hours at 5 minutes, at most 18 hours before. The remaining wrong cases are gaps with fast flow and wheels that turn earlier than 0.9.

### After group 2 (D3 and D4, without D2)

The planner's scripts, run on the code before group 2 and after it:

- **Archive:** the same readings are accepted and refused as before (calibrated 5 refused, model 112, opencv 0). No digit error occurs in it, so D3 and D4 change nothing there; the steps of 0.1 m³ wait for D2.
- **Debug log:** 4 m³ too low for 6.6 hours, 1.6 of them without a problem reported → 0.4 hours, all reported.
- **Invented household, off by more than 0.5 m³ without a problem reported:** every minute 0–40 % → 0 %; every 5 minutes 0–12 % → 0 %; every 5 minutes with gaps 0.1–12 % → 0.05–0.13 %; every hour 3.2–3.8 % → 2.7–3.1 %. (The numbers before include the high-water mark, as in the table above.)
- **Refused:** every minute 3.0–3.8 % → 2.1 %; every 5 minutes 3.3–3.5 % → 2.4 %; with gaps 3.3–3.6 % → 2.5–3.2 %. The longest refusal after a gap was 19 hours at 5 minutes.

### After group 3 (D2)

The same scripts, on the code before group 3 and after it. The published value follows every fall here, as in the tables above.

- **Archive, every frame:** calibrated 5 refused → 1 waiting; model 112 → 55, 20 of them waiting; opencv 0 → 0. Longest wait 5 → 1, 5 → 5 and 0 → 0 readings. Frames with a wrong published value: 6 → 0, 97 → 0, 0 → 0. Every fifth frame in model mode: 37 → 22 refused, 33 → 10 of 175 wrong. All as in "Measured effect".
- **Debug log:** unchanged for the error of 4 m³ (0.4 hours, all reported). Off by more than 0.05 m³ without a problem reported: 4.8 → 4.0 hours.
- **Invented household** (120 days instead of the length used for group 2, so the numbers before differ slightly):

| | Refused or waiting | Off by 0.05 to 0.5 m³ | Off by more than 0.5 m³ without a problem reported |
|---|---|---|---|
| every minute, normal | 2.1 % → 0.4 % | 0.4 % → 0 % | 0 % → 0 % |
| every 5 minutes, normal | 2.2–2.3 % → 0.5–0.6 % | 0.4 % → 0.02–0.03 % | 0 % → 0 % |
| every 5 minutes, with gaps | 2.5–3.4 % → 0.9–1.7 % | 0.4 % → 0.03–0.04 % | 0.08–0.12 % → 0.08–0.12 % |
| every hour, normal | 10.3–10.5 % → 10.7–10.9 % | 1.2–1.3 % → 1.1 % | 1.7–2.1 % → 1.8–2.1 % |

**Steady flow for two hours,** at 1, 5 and 15 minutes between readings: up to 1.4 m³ per hour nothing waits at 1 and 5 minutes, except steps of exactly 0.1 m³ (1.2 m³ per hour at 5 minutes). No wait was longer than two readings. Not changed by D2: a flow above the hourly limit is refused as soon as the average is above it too, and at 15 minutes every flow above 0.6 m³ per hour is above `max_rate_per_reading` and refused until it ends.

### Final check (all groups, with the hold of D1)

`scripts/replay_archive.py`, on the code before group 1 and after group 4: the same recognised frames through `process_reading` of both, starting with a value entered by hand. A frame is wrong if the value is more than 0.015 m³ away from the running median of the OpenCV totals.

| Dials | Frames | Refused | Waiting | Longest row without an accepted one | Accepted value wrong | Published value wrong |
|---|---|---|---|---|---|---|
| calibrated | all 875 | 5 → 0 | 0 → 1 | 5 → 1 | 6 → 0 | 868 → 0 |
| model | all 875 | 112 → 35 | 0 → 20 | 5 → 5 | 97 → 0 | 870 → 0 |
| opencv | all 875 | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| calibrated | every fifth | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| model | every fifth | 37 → 18 | 0 → 4 | 5 → 5 | 33 → 10 | 174 → 174 |
| opencv | every fifth | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |

The accepted value is as good as in "Measured effect" in every row. **The published value is not better than before in one row:** the model and every fifth frame. There, one error of 0.1 m³ gets through, and the published value is held (D1) until 0.1 m³ of water has been used, which did not happen in the rest of these 15 hours.

Every fifth frame can start at five different frames. Of these 15 runs (three modes), 6 had a wrong published value for most of the time before and 4 have it now: three with the model and one with calibrated dials. In all four the first dial is misread while 0.01 m³ flows, in the first minutes of the archive. This is the limit named in D2, "an error of 0.1 m³ while water flows": the step is no multiple of 0.1 m³ and its flow stays below 1.5 m³ per hour at 5 minutes. The accepted value is right again after 6 to 10 readings. During the hold, the status and the raw sensor show the right value, but the health result is `ok`. With one reading per minute the same error has a flow above the limit and waits.

## Risks / Trade-offs

- [A correction shows as a negative bar in the energy dashboard] → Intended; the sum is right. README explains it.
- [A `utility_meter` keeps a corrected error] → Rare because of D2. README names the option "net consumption".
- [Automations that know all values of the status sensor meet the new value `waiting`] → README.
- [A held value is up to 0.15 m³ too high for some hours] → Decision of the owner. The status names it, and the raw sensor has the accepted value.
- [Automations expect a value that never falls] → Upgrade note: it falls only for large corrections, values entered by hand and new cycles.
- [After an install or a reset the first value comes three readings later, or only by hand] → The status says so. With rare triggers, entering the value is quicker.
- [After a gap the value can be refused for a day or longer if little water is used] → The problem sensor is on, the reason names the digit, and entering the value ends it.
- [A wheel that turns before 0.9 or after 0.1 gives an error of 1 m³ after a gap] → Accepted. It is corrected once the wheel is clear, and now also in Home Assistant.
- [A reset after a value that was more than 10 % too high counts the right value as a new meter] → The text next to Reset and the README say to enter the right value instead.
- [`water_usage_raw` also carries refused readings, so its own statistics can be wrong when the meter rolls over or is replaced] → As today; `water_usage` is the entity for the energy dashboard.
- [A new meter without a reset subtracts the old meter value] → README and the text next to Reset say when to use it.
- [The share of 0.8 was measured with one model] → Task 2.1 repeats it with the pretrained model on the test images; the constants stand in one place.
- [Regression models take longer per reading] → Up to 0.75 s with the models measured (D6). A much larger model or a slower CPU takes longer in proportion: about four times the time its dials took before.

## Migration Plan

The update needs no action. The first accepted reading follows D1; an install with a value held too high by more than the limit sees one correction. Home Assistant updates the state class through discovery and keeps ids and history.

After a rollback between a reset and the first new reading, the old version holds the value from before the reset until it is reset again. Otherwise, after a rollback, the old version reads the state file, ignores `last_reset` and announces `total_increasing` again. If it writes the file, `last_reset` is lost; in the next update it stays absent until the next cycle, which was checked to be harmless.
