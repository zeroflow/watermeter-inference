# Tasks

Each group is for one fresh agent and lands with its tests and docs. Groups 1 to 4 follow each other; 5 and 6 are independent. Do not run groups 1 to 4 at the same time as the change for F2 to F9 (D10). Sequence tests use `tests/unit/reading_scenarios.py` (real service, fake camera, recognition, broker and clock). Write each test first and see it fail. All values are invented.

## 1. Published value (D1, D7)

- [x] 1.1 Add `last_reset` to `StateStore`, keep it and `published_value` on a reset; verify round trip, an old file without the key, reset, and that `StateStore` of the current release reads the new file
- [x] 1.2 Publish by the rule of D1 (hold a small excess, follow a large one) and detect a new cycle; verify sequences for an excess below, at and above the limit, several small steps back, the end of a hold, a restart during a hold, a slightly lower value entered by hand, reverse flow, rollover, rollover plus restart, reset with the same and with a new meter, manual value, and update from a file with a held value
- [x] 1.3 Send the state class `total` and the `last_reset` template for both usage sensors; verify the discovery payload, and that the state carries no `last_reset` before the first cycle
- [x] 1.4 Verify the statistics: a test with a small copy of the recorder's sum rule that gives the results of the table in design.md for the messages of 1.2
- [x] 1.5 Keep the finding "Home Assistant shows another value" for the time of a hold, with both values and when it ends; rename `published_high_water`; verify `test_reading_view.py` and that no text or comment still says that the value never falls
- [x] 1.6 README: upgrade note, when the value is held and when it falls, negative bar, `utility_meter`, when to use Reset; verify that the text next to Reset on the Config page agrees

Notes for the next groups:

- Rollover: tested with six equal readings after it, because until D4 the reading is refused as a step back. With water running, or as an ordinary step, it can only pass after group 2 (2.2). Then change `test_rollover_and_restart` and the two rollover rows of `test_statistics_of_the_sent_messages` in `test_published_value.py` to a direct step. The value given to `follow_accepted` must already be reduced by the range.
- A meter without digits is only read with separate images per position; with a whole image every reading is skipped. The cycle for it is tested on the rule, not on a sequence.
- `tests/fixtures/reading_outputs.json` freezes the warnings, among them "Consider using /reset", which is no longer good advice for a wrong value. Change the text when group 3 or 4 changes the recorded outputs.

## 2. Forming the value (D3, D4)

- [x] 2.1 Let the digits classifier return the digit it has read; verify tests for a clear digit, NAN with a clear second class, two digits close together and a confident NAN; repeat the measurement on the labelled digits with the pretrained and the debug model and record both in design.md
- [x] 2.2 Replace `resolve_digits` by the rules of D4, pass the time since the last accepted reading, accept a rollover as a step; verify a table test per rule, and for all wheel positions, 1 to 4 dials and gaps of 5 minutes and 5 days that the result is right or refused
- [x] 2.3 Keep the runs of agreeing readings over an unresolved one; an unclear digit does not count for a run on meters without dials; verify sequences for a gap, NAN in between, recovery once the wheel is clear, and a digit misread for eight hours
- [x] 2.4 Texts for `digit_ambiguous` and `digit_contradicts` in `reading_view.py`; verify that each names the position, what happens next and the manual value, and that Home shows them in the scenarios of 2.3

Notes for the next groups:

- `calculate_total` takes `hours` and returns two new facts next to the total: `clear` (every digit counts as read, also without a previous value: 4.1 can use it) and `rolled_over`. `evaluate` gets both. For a rollover the step must be measured from `start`, not from `previous_value`.
- Unresolved readings do not touch the runs any more. The run of D2 needs its own rule: every other reading ends it.
- Test readings with dials at .0 or .9 and digits that do not fit are now refused as `digit_contradicts`, not as a jump. Use values such as 90.5 for a jump.
- A digit changed by the correction engine has a low confidence, so it counts as unread on a meter with dials.
- `tests/fixtures/reading_outputs.json` names its changed entries in `test_reading_findings.py`. The hint of STUCK is done.

## 3. Accepting a step (D2)

- [x] 3.1 Let doubtful steps wait for three readings; verify sequences: single and double error of the first dial, real fast flow at 1 and 5 minutes, normal use without delay, an error while water flows, one dial only, `enable_rate_limit: false`
- [x] 3.2 Verify the run upwards takes the lowest value and that `reanchor_after: 0` switches both runs off; both tests must fail when the rule is changed by hand
- [x] 3.3 Text for `step_waits`, state "check" and not a fault; verify in `test_reading_view.py` and `test_reading_findings.py`
- [x] 3.4 Update the comments in `config.yaml` and the README section on plausibility; verify the config comment tests

Notes for the next groups:

- The wait is `PlausibilityChecker._wait`; `AgreeingSteps` in `reanchor.py` only compares values with each other. For the first value call it in the branch `previous_value is None`, with the reading itself as the step, and accept when it returns None. This must not depend on `enable_rate_limit`. A wheel that is turning (`first_value_unclear`) is a rejection and must call `end_wait`; an unresolved reading already does.
- `PlausibilityResult.waiting` is all the service needs: status `waiting`, no rejection, and `MeterState.waiting_since` for the age limit. Without a previous value nothing is sent over MQTT, as for a rejection.
- The sentence of `step_waits` needs a second text for `previous: None` (`_step_waits` in `reading_view.py`; it formats `previous` now).
- In tests, `accept` in `test_published_value.py` reads a value until it counts. A step of exactly 0.1 m³ always waits; use 0.09 where the wait is not the subject.

## 4. First value and lost value (D5, D9)

- [x] 4.1 Accept a first value only if it is readable and three readings agree; verify sequences for black images, one clear misread, a turning wheel, rest, a value entered by hand, a reset, a restart while waiting, digits only, dials only, and with the confirmation flow on; existing tests that start with one reading get a helper for the start value
- [x] 4.2 Verify that the one-shot mode gives the same output and exit code as before on the test image
- [x] 4.3 Tell a damaged state file from a missing one and keep it aside; verify every kind of damage in `reliability_damaged.py` (empty, cut, binary, other JSON, text or NaN as value, unusable time), a directory without write permission, and that the copy goes with the first stored value and with a reset
- [x] 4.4 Health reason `value_lost`; verify that the problem is on at the start, survives a restart, ends with an accepted, entered or reset value, and does not appear without a state file
- [x] 4.5 Texts for `first_value_unclear`, `step_waits` without a previous value and `value_lost`; README: first value, and what to do after a loss; verify that Home shows them in the scenarios of 4.1 and 4.4
- [x] 4.6 Run `reliability_lost_baseline.py` on a throwaway container; verify that 777.8888 is never published, the problem is on until the camera is back, and the right value follows

Notes for the next groups:

- The test image cannot give a first value: one digit has 62 % and the last wheel is turning. `dashboard_health_check.py` and `health_check.py` enter the value by hand. 4.6 and the damaged files of 4.3 were run on an invented meter at rest: the test image with its first dial turned by 150 degrees, and all three digit regions on the second digit.
- 7.2: a replay needs a start value entered by hand, or it measures the first value too. 7.3: the first value is refused by decision while the wheel turns.
- 7.5: start from a state file with a value; an empty `/data` waits for the first value.
- In tests, `Bench.start(value)` enters the start value by hand. A value with the first dial at 0 or 9 cannot be a first value from readings.
- For the backlog (7.6): a meter with dials only is never read. `_read_once` and the health result need `detection.digits.rois` in both image modes, so it only works with separate images and digit regions left in the config. The tests for dials only use that.
- `tests/fixtures/reading_outputs.json`: the hashes no longer depend on the order of the keys in the status. How they were checked is in `test_reading_findings.py`.
- For `flag-hidden-faults` (F4): `StateStore.save` ends the loss as soon as there is a value, also if it could not be written. The damaged copy then stays and marks the loss again after a restart, unless a readable `state.json` is there.

## 5. Dial confidence (D6)

- [x] 5.1 Confidence from shifted copies in `Regressor`, for all its predict methods; verify tests for stable, unstable and across zero, that the reading itself is unchanged on the archived images, and the added time per reading on the CPU (record it in design.md)
- [x] 5.2 Leave `low_confidence` findings out of `min_warnings`; verify that one unsure position asks nothing, two ask, and another warning still asks
- [x] 5.3 Close BL-33; README: what the confidence of a dial means; verify the text against the behaviour

## 6. Connection loss in CI (D8)

- [x] 6.1 Add the case "refresh of Home fails while `/health` answers", and an accepted reading before the connection is lost, to `scripts/dashboard_health_check.py`; verify that removing the error handling in `dashboard.js` and emptying `connection.js` each make the script fail
- [x] 6.2 Run it in `docker.yml` after the smoke test, with a pinned Playwright and the Chrome of the runner; keep the screenshots of a failed run; verify the workflow syntax locally, and after the push that the step passes and takes less than two minutes

## 7. Final check

- [x] 7.1 Add `scripts/replay_archive.py`: recognise archived frames once, save the result, replay it through the current rules and print counts and differences, never readings; remove `replay_plausibility.py` and `replay_cascade.py`; verify it on a copy of three frames
- [x] 7.2 Replay the whole archive with the code before this change and after it, in all three dial modes, every frame and every fifth, accepted and published value separately; verify that the new result is not worse than "Measured effect" in design.md, and record the comparison there
- [x] 7.3 Run the attack scenarios of the review for R1 to R8, starting from a value entered by hand where the first reading is not the subject; verify that all pass, except those where the reading is refused by decision (first value, wheel between digits), which must end as a reported problem
- [x] 7.4 Run unit, regression and export tests and `ruff`; verify all pass
- [x] 7.5 Start a throwaway instance with a throwaway broker, upgrade its `/data` from the last release, and let it read the test image; verify the discovery and state messages. A real Home Assistant (throwaway container) shows the usage entity with its old id and history, a correction and a rollover with the right statistics
- [x] 7.6 Add R11 to R15 and "meters read once an hour or less often" to `backlog.md`; verify that each names its finding and effect
- [ ] 7.7 Maintainer: after the update of the debug instance, check the usage entity, its history and the energy dashboard in the real Home Assistant

Notes:

- 7.2: numbers in design.md, "Final check". The published value keeps an error of 0.1 m³ if the first dial is misread while water flows (limits of D1 and D2).
- 7.3: of the 20 scenarios, 12 pass with the start value entered by hand. Three got the decided result as their expectation and pass: the first value while the wheel turns, a wheel between two digits after a downtime (both refused, reported, and right again once the wheel is clear), and a small reverse flow (held, and the status names both values). Two concerned the old confidence of regression dials and pass with the one of D6. Three fail and go to the backlog, none about R1 to R8: a restart ends the alarm (R11, BL-109), a declined value in `/api/status` (R12, BL-110), and a declined first value in the rate history (R13, BL-98).
- 7.3, 14 more cases: rollover with a misread back, a day at rest at 999.9999 / 0.0000, a restart during a hold, a restart during rejections, and gaps of 10 minutes to 5 days. All pass within the limits named in design.md (exactly 1 m³ used in a gap, and more than a tenth of the peak flow over the whole gap).
- 7.5: Home Assistant 2026.12.3, invented meter at rest as in 4.6, "last release" built from the code before group 1. Before the update that version held 333.9000 while 333.5233 was accepted. After it: same entity id, registry entry and history, state class `total`, no `last_reset`, 333.5233. Statistics sum: the update took back the 0.3767 that was too much, a correction by the readings went +0.4767 and −0.4767, a small excess was held, and a rollover by a reading from 999.9500 to 0.0233 added 0.0233 with one `last_reset`. A restart announced no second cycle.
- After merging group 3 of `flag-hidden-faults`: 7.2 (after side), 7.3 and 7.4 repeated with the same results. `compare_inference.py` had to follow: its replay used the real monotonic clock and sent the same bytes for every frame, so steps waited for ever and nothing agreed. 7.5 was not repeated, because the messages and the published value did not change.
