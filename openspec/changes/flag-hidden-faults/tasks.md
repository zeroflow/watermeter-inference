# Tasks

Each group is for one fresh agent and lands with its tests and docs. Do them in this order; groups 1 to 3 change `health.py` one after the other. Do not run them at the same time as `publish-correct-readings` (D9). Write each test first and see it fail. All values are invented. The reproductions named here belong to the reliability review; if they are no longer available, build the case from its description in the review report. Containers use their own names, port and image tag.

## 1. Alignment fails closed (F2, D1)

- [ ] 1.1 Fail with `reference_missing` or `reference_unusable` when `features` has neither a usable reference nor two markers, and read the reference with `imdecode`; verify a test per row of the table in D1, with a missing, empty, half and grey reference, and change `test_missing_reference_without_markers_passes_through`, which fixes the old behaviour
- [ ] 1.2 Text and hint for every alignment reason in `health.py`; verify that each reason used in `image_pipeline.py` and `feature_alignment.py` has one, and that Home, the API and the health message show the hint for a missing reference
- [ ] 1.3 Store a reference image only if it is complete, through one function for both routes; verify text, half image, full disk (old image stays) and success; close BL-106
- [ ] 1.4 Verify the installs that must not change: shipped config without regions, config without `alignment`, `template` with no and with two markers, one-shot test config (`oneshot_test.sh`)
- [ ] 1.5 README: health table, how to repair a lost reference, how to run without alignment, upgrade note; verify with `reliability_lost_data.py` that nothing is published until a new reference exists, and that following the text brings the readings back

## 2. Age and repeated images (F3, F8, D2, D3)

- [ ] 2.1 Hand ages from the monotonic clock to `evaluate`; verify tests with separate wall and monotonic clocks: ahead at the start and then corrected, jumps of days in both directions, restart with an old and with a future time, declined confirmation, reset, daylight saving
- [ ] 2.2 Reason `image_repeated`, from a hash of the fetched data and the time between first and latest fetch; verify the scenarios of the spec with a fake clock, plus: failed fetch in between, separate images, restart, `mqtt` limit, own `max_reading_age_minutes`, and that the result never says so while bytes change
- [ ] 2.3 Offer "this image is new" for each reading as a field of the service; verify a test for first, same and changed image
- [ ] 2.4 Text with the duration and the setting; health table and upgrade note in the README, with the interval of AI-on-the-edge cameras; long age limit in `debug_clean.sh`; verify that a clean container with regions still shows no problem after the default limit, using a shorter interval or a faked clock
- [ ] 2.5 Verify with `reliability_misc.py frozen` and `reliability_clock.py` that both problems appear in the health message and end with a new image or reading

## 3. Storage (F4, F6, D4, D5)

- [ ] 3.1 Content in memory, last error and retry in `StateStore`; verify tests: failed save then a save of one field only, failed clear, retry after an accepted and after a rejected reading, a waiting confirmation is never stored, directory that cannot be created
- [ ] 3.2 Reason `value_not_stored`; verify that the value is still published, the problem ends after the retry, and other problems come first
- [ ] 3.3 Answer 500 with cause and `applied` for setting and resetting; verify route tests, and in a browser that the Config page shows the error
- [ ] 3.4 One helper for damaged JSON files, used by metrics, failure history and collection counters; verify every kind of damage in `reliability_damaged.py data`, a wrong type in each section, a read-only directory, and that a file without read permission is not renamed
- [ ] 3.5 README: health table and what to do; verify with `reliability_disk.py data-full` and `readonly` that the problem appears and ends, and that no value is lost once there is space again

## 4. Configuration (F5, D6)

- [ ] 4.1 Turn the prototype run into a test: every setting of the schema missing, empty, text, list, section, negative, zero, fraction and NaN; each time start, health, Home, MQTT start with a fake client, one reading and a reload; verify that it fails today in the 25 known places
- [ ] 4.2 `config_check.py` and its use in `load_runtime_config`; verify that 4.1 passes, that all committed versions of `config.yaml` and the test configs give the same runtime config as before and no finding, and that no message contains a value
- [ ] 4.3 Refuse unusable settings in the editor; verify the cases of `reliability_config_editor.py`, that numbers as text and small letters are accepted, that other pages can save with an old bad value in the file, and that a restart works after every accepted save
- [ ] 4.4 Name unusable settings on the Config page and in the log, once per load; verify page test and log
- [ ] 4.5 Log file that cannot be opened, and `config.yaml` that is not valid YAML; verify in a container that the first starts, and that the last log lines of the second name line and column without a traceback or content
- [ ] 4.6 README and `DOCKER.md`: what counts as default, what is refused, how to repair an unreadable file; verify the texts against the behaviour

## 5. Training images and recognition (F7, F9, D7, D8)

- [ ] 5.1 Save training images after the value, in a worker thread, with a temporary name, and catch errors; verify tests for low-confidence images and data collection: full, read-only, missing directory, error logged once, no leftover file, same reading and same warnings as before
- [ ] 5.2 Line on the Label page while saving fails; verify page test, and `reliability_disk.py training-full` with accepted readings throughout
- [ ] 5.3 Recognition in a worker thread with the time of the current position; verify the same predictions for all dial modes with correction on and off, that `/health` answers during a slow recognition, and measure the duration per reading before and after (record it in D8)
- [ ] 5.4 Limit of 120 s, failed reading and published problem; verify with a fake clock and a recognition that hangs, one that is slow at every position but below the limit, one that waits for a model reload, and a running training
- [ ] 5.5 End the process once, or stay up if no recognition has worked; verify the order problem, offline, exit code 1 with a replaced exit function, that a hang after the start never ends the process, and that ROI test and model change answer with an error instead of waiting
- [ ] 5.6 `DOCKER.md`: why the restart policy matters, what restarts by itself and what does not; verify with `reliability_misc.py hang` and a restart policy that the container restarts once and reads on, and that with a permanent hang it stays up with the problem on for 10 minutes

## 6. Final check

- [ ] 6.1 Run unit, regression, export and integration tests and `ruff`; verify all pass
- [ ] 6.2 Repeat all reproductions of F2 to F9 on one image; verify that every fault is either reported as a problem or has no effect, and record the results in the review report
- [ ] 6.3 Upgrade a copy of config and data from the last release on a throwaway instance; verify that it reads without edits, no new problem appears with a changing test image, and going back to the old version works
- [ ] 6.4 Add F10 to F20 to `backlog.md` with finding and effect; verify that none is there twice: F17 belongs to BL-94, F15 and F16 to BL-97, and F14 only as far as `publish-correct-readings` leaves it open
- [ ] 6.5 Maintainer: after the update of the debug instance, check for a day that no false problem appears in Home Assistant
