# Tasks

Each group is for one fresh agent and lands with its tests and docs. Groups 1 to 3 follow each other; 4 and 5 are independent. Sequence tests use `tests/unit/reading_scenarios.py` (real service, fake camera, recognition, broker and clock). Write each test first and see it fail. All values are invented.

## 1. Published value (D1, D7)

- [ ] 1.1 Add `last_reset` to `StateStore`, keep it and `published_value` on a reset; verify round trip, an old file without the key, reset, and that `StateStore` of the current release reads the new file
- [ ] 1.2 Publish the accepted value and detect a new cycle; remove `allow_decrease` and the clamp, also in `confirmation.py`; verify sequences for correction, reverse flow, rollover, rollover plus restart, reset with the same and with a new meter, manual value, and update from a file with a held value
- [ ] 1.3 Send the state class `total` and the `last_reset` template for both usage sensors; verify the discovery payload, and that the state carries no `last_reset` before the first cycle
- [ ] 1.4 Verify the statistics: a test with a small copy of the recorder's sum rule that gives the results of the table in design.md for the messages of 1.2
- [ ] 1.5 Remove the finding "Home Assistant shows another value"; rename `published_high_water`; verify `test_reading_view.py` and that no text or comment still says that the value never falls
- [ ] 1.6 README: upgrade note, negative bar, `utility_meter`, when to use Reset; verify that the text next to Reset on the Config page agrees

## 2. Forming the value (D3, D4, D5)

- [ ] 2.1 Let the digits classifier return the digit it has read; verify tests for a clear digit, NAN with a clear second class, two digits close together and a confident NAN; repeat the measurement on the labelled digits with the pretrained and the debug model and record both in design.md
- [ ] 2.2 Replace `resolve_digits` by the rules of D4, pass the time since the last accepted reading, accept a rollover as a step; verify a table test per rule, and for all wheel positions, 1 to 4 dials and gaps of 5 minutes and 5 days that the result is right or refused
- [ ] 2.3 Refuse an uncertain first value; verify the install scenarios, and that the one-shot mode gives the same output and exit code as before on the test image
- [ ] 2.4 Keep the runs of agreeing readings over an unresolved one; an unclear digit does not count for a run on meters without dials; verify sequences for a gap, NAN in between, recovery once the wheel is clear, and a digit misread for eight hours
- [ ] 2.5 Texts for `digit_ambiguous`, `digit_contradicts` and `first_value_unclear` in `reading_view.py`; verify that each names the position, what happens next and the manual value, and that Home shows them in the scenarios of 2.3 and 2.4

## 3. Accepting a step (D2)

- [ ] 3.1 Let doubtful steps wait for three readings; verify sequences: single and double error of the first dial, real fast flow at 1 and 5 minutes, normal use without delay, an error while water flows, one dial only, `enable_rate_limit: false`
- [ ] 3.2 Verify the run upwards takes the lowest value and that `reanchor_after: 0` switches both runs off; both tests must fail when the rule is changed by hand
- [ ] 3.3 Text for `step_waits`, state "check" and not a fault; verify in `test_reading_view.py` and `test_reading_findings.py`
- [ ] 3.4 Update the comments in `config.yaml` and the README section on plausibility; verify the config comment tests

## 4. Dial confidence (D6)

- [ ] 4.1 Confidence from shifted copies in `Regressor`, for all its predict methods; verify tests for stable, unstable and across zero, that the reading itself is unchanged on the archived images, and the added time per reading on the CPU (record it in design.md)
- [ ] 4.2 Leave `low_confidence` findings out of `min_warnings`; verify that one unsure position asks nothing, two ask, and another warning still asks
- [ ] 4.3 Close BL-33; README: what the confidence of a dial means; verify the text against the behaviour

## 5. Connection loss in CI (D8)

- [ ] 5.1 Add the case "refresh of Home fails while `/health` answers", and an accepted reading before the connection is lost, to `scripts/dashboard_health_check.py`; verify that removing the error handling in `dashboard.js` and emptying `connection.js` each make the script fail
- [ ] 5.2 Run it in `docker.yml` after the smoke test, with a pinned Playwright and the Chrome of the runner; keep the screenshots of a failed run; verify the workflow syntax locally, and after the push that the step passes and takes less than two minutes

## 6. Final check

- [ ] 6.1 Add `scripts/replay_archive.py`: recognise archived frames once, save the result, replay it through the current rules and print counts and differences, never readings; remove `replay_plausibility.py` and `replay_cascade.py`; verify it on a copy of three frames
- [ ] 6.2 Replay the whole archive with the code before this change and after it, in all three dial modes, every frame and every fifth; verify that the new result is not worse than "Measured effect" in design.md, and record the comparison there
- [ ] 6.3 Run the attack scenarios of the review for R1 to R8; verify that all pass, except those where the reading is refused by decision (first value, wheel between digits), which must end as a reported problem
- [ ] 6.4 Run unit, regression and export tests and `ruff`; verify all pass
- [ ] 6.5 Start a throwaway instance with a throwaway broker, upgrade its `/data` from the last release, and let it read the test image; verify the discovery and state messages. A real Home Assistant (throwaway container) shows the usage entity with its old id and history, a correction and a rollover with the right statistics
- [ ] 6.6 Add R11 to R15 and "meters read once an hour or less often" to `backlog.md`; verify that each names its finding and effect
- [ ] 6.7 Maintainer: after the update of the debug instance, check the usage entity, its history and the energy dashboard in the real Home Assistant
