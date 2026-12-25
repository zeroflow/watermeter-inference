# Tasks

Each group is for one fresh agent and lands with its tests and docs. Do them in this order. **Groups 1 and 2 can be done at once,** also before or beside `publish-correct-readings`: they do not touch `plausibility.py`, `persistence.py` or `watermeter_service.py`. **Groups 3 to 6 start after that change is on `main`** (D9). Write each test first and see it fail. All values are invented. The reproductions named here belong to the reliability review; if they are no longer available, build the case from its description in the review report. Containers use their own names, port and image tag.

## 1. Alignment fails closed (F2, D1) — can start now

- [x] 1.1 Fail with `reference_missing` or `reference_unusable` when `features` has neither a usable reference nor two markers, and read the reference with `imdecode`; verify a test per row of the table in D1, with a missing, empty, half and grey reference, and change `test_missing_reference_without_markers_passes_through`, which fixes the old behaviour
- [x] 1.2 Text and hint for every alignment reason in `health.py`; verify that each reason used in `image_pipeline.py` and `feature_alignment.py` has one, and that Home, the API and the health message show the hint for a missing reference
- [x] 1.3 Store a reference image only if it is complete, through one function for both routes; verify text, half image, full disk (old image stays) and success; close BL-106
- [x] 1.4 Verify the installs that must not change: shipped config without regions, config without `alignment`, `template` with no and with two markers, one-shot test config (`oneshot_test.sh`)
- [x] 1.5 README: health table, how to repair a lost reference, how to run without alignment, upgrade note; verify with `reliability_lost_data.py` that nothing is published until a new reference exists, and that following the text brings the readings back

## 2. Configuration (F5, D6) — can start now

- [x] 2.1 Turn the prototype run into a test: every setting of the schema missing, empty, text, list, section, negative, zero, fraction and NaN; each time start, health, Home, MQTT start with a fake client, one reading and a reload; verify that it fails today in the 25 known places (it found 88 settings). A log file or directory that cannot be used stays an expected failure until group 4
- [x] 2.2 `config_check.py` and its use in `load_runtime_config`; verify that 2.1 passes, that all committed versions of `config.yaml` and the test configs give the same runtime config as before and no finding (done with a script over the git history: 36 of 46 identical, the 10 oldest only gain settings without which the code fails; the test covers the current files), and that no message contains a value
- [x] 2.3 Refuse unusable settings in the editor; verify the cases of `reliability_config_editor.py`, that numbers as text and small letters are accepted, that other pages can save with an old bad value in the file, and that a restart works after every accepted save
- [x] 2.4 Name unusable settings on the Config page and in the log, once per load; verify page test and log
- [x] 2.5 End with one message if `config.yaml` is not valid YAML; verify in a container that the last log lines name line and column without a traceback or content
- [x] 2.6 README and `DOCKER.md`: what counts as default, what is refused, how to repair an unreadable file; verify the texts against the behaviour

## 3. Repeated images and age (F3, F8, D2, D3)

- [x] 3.1 `image_watch.py`: image id, first arrival, time between first and latest fetch; reason `image_repeated`; verify the scenarios of the spec with a fake clock, plus: failed fetch in between, separate images, restart, `mqtt` limit, own `max_reading_age_minutes`, and that the reason never appears while bytes change
- [x] 3.2 Pass the image id to `evaluate`; a repeat changes no run, no rejection counter, no flow time and no rate history, also when it is declined in the confirmation; verify sequences for first value, doubtful step, baseline moved up and down, each with one picture repeated and with a new picture every fifth reading; the same picture after a reset and after a changed region; and that all sequences of `publish-correct-readings` still pass
- [x] 3.3 Camera stubs that send different bytes: nginx config for `debug_clean.sh` and `scripts/health_check.py`, counter in the fake cameras of the unit tests; verify that a clean container with regions gets its first value from an invented meter at rest (the test image with its first dial turned by 150 degrees and all three digit regions on the second digit; the test image itself cannot give one) and shows no problem after the limit (short interval, limit of 1 minute), and that `scripts/health_check.py`, `scripts/dashboard_health_check.py`, `oneshot_test.sh` and `test_oneshot.py` pass
- [x] 3.4 One function for the time since the last accepted value, from the monotonic clock, used by health, plausibility, confirmation and correction; verify with separate wall and monotonic clocks: ahead at the start and then corrected, jumps of days in both directions, restart with an old and with a future time (health counts from the start, also after the clock has passed that time; the value as after one day), declined confirmation, reset, daylight saving; verify with a test that no other code subtracts `last_update_time` from the clock
- [x] 3.5 Text with the duration and the setting; health table and upgrade note in the README, with the interval of AI-on-the-edge cameras; verify with `reliability_misc.py frozen` and `reliability_clock.py` that both problems appear in the health message and end with a new image or reading

## 4. Storage (F4, F6, D4, D5)

- [x] 4.1 Content in memory, last error and retry in `StateStore`; verify tests: failed save then a save of one field only, failed clear, retry after an accepted and after a rejected reading, a waiting confirmation is never stored, directory that cannot be created, a rollover on a full disk followed by space and a restart (one cycle), and the lost-value marker with a failed save
- [x] 4.2 Reason `value_not_stored`; verify that the value is still published, the problem ends after the retry, and other problems come first
- [x] 4.3 Answer 500 with cause and `applied` for setting and resetting; verify route tests, and in a browser that the Config page shows the error
- [x] 4.4 Make the renaming of a damaged `state.json` one helper, also used by metrics, failure history and collection counters; verify every kind of damage in `reliability_damaged.py data`, a wrong type in each section, a read-only directory, and that a file without read permission is not renamed, and that the tests for `value_lost` still pass
- [x] 4.5 Go on without a log file that cannot be opened; verify that the service starts and says so, and remove the expected failures of 2.1
- [x] 4.6 README: health table and what to do; verify with `reliability_disk.py data-full` and `readonly` that the problem appears and ends, and that no value is lost once there is space again

Notes for the next groups:

- `json_files.py` writes and checks the JSON files; `cause()` gives the text of an error without the path. A failed write of `collection_counts.json` still raises into the reading, and `DataCollector` still ends the start if the training directory cannot be created: both belong to 5.1.
- `failure_history.json` is only read when an alignment fails, so a damaged one is put aside then, not at the start.
- `reliability_disk.py` and `reliability_damaged.py` need two changes to run now: the start value entered by hand, and a camera that sends other bytes each time.

## 5. Training images and recognition (F7, F9, D7, D8)

- [x] 5.1 Save training images after the value, in a worker thread, with a temporary name, and catch errors; verify tests for low-confidence images and data collection: full, read-only, missing directory, error logged once, no leftover file, same reading and same warnings as before
- [x] 5.2 Line on the Label page while saving fails; verify page test, and `reliability_disk.py training-full` with accepted readings throughout
- [x] 5.3 Recognition in a worker thread with the time of the current position; verify the same predictions for all dial modes with correction on and off, that `/health` answers during a slow recognition, and measure the duration per reading before and after (record it in D8)
- [x] 5.4 Limit of 120 s, failed reading and published problem; verify with a fake clock and a recognition that hangs, one that is slow at every position but below the limit, one that waits for a model reload, and a running training
- [x] 5.5 End the process once, or stay up if no recognition has worked; verify the order problem, offline, exit code 1 with a replaced exit function, that a hang after the start never ends the process, and that ROI test and model change answer with an error instead of waiting
- [x] 5.6 `DOCKER.md`: why the restart policy matters, what restarts by itself and what does not; verify with `reliability_misc.py hang` and a restart policy that the container restarts once and reads on, and that with a permanent hang it stays up with the problem on for 10 minutes

## 6. Final check

- [x] 6.1 Run unit, regression, export and integration tests and `ruff`; verify all pass
- [x] 6.2 Repeat all reproductions of F2 to F9 on one image; verify that every fault is either reported as a problem or has no effect, and record the results in the review report
- [x] 6.3 Upgrade a copy of config and data from the last release on a throwaway instance; verify that it reads without edits, no new problem appears with a changing test image, and going back to the old version works
- [x] 6.4 Add F10 to F17, F19 and F20 to `backlog.md` with finding and effect; verify that none is there twice: F17 belongs to BL-94, F15 and F16 to BL-97, F14 only as far as `publish-correct-readings` leaves it open. Verify F18 with `reliability_clock.py` and close it
- [ ] 6.5 Maintainer: after the update of the debug instance, check for a day that no false problem appears in Home Assistant

Notes on 6.3 and 6.4:

- There is no release tag. The "last release" was a build of `369f56a`, the last state without any part of this change or of `publish-correct-readings`. Config and data were invented, once with `features` and once without alignment. An older version drops `last_reset` when it stores the next value; it reads on without a problem, and so does the new version after that.
- F14 is not in the backlog: `publish-correct-readings` leaves nothing of it open. Text or NaN as value is reported as a lost value, a damaged time or history is ignored. F18 is closed by D3.
