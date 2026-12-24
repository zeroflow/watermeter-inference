# Tasks

## 1. Health definition

- [x] 1.1 Add the `health` module and its config schema entries (D1, D6); verify a table test with fixed clocks for every reason, both trigger modes, the grace period, manual values and reset
- [x] 1.2 Use it in the service and `/api/status`; verify the existing pipeline status tests and a new one for 10 rejections
- [x] 1.3 Add the 60-second loop (D2); verify that health turns to a problem while a reading hangs on a blocked fetch

## 2. Availability

- [x] 2.1 Will, `online`, `offline` and the stop sequence (D4); verify call order in unit tests, and with a throwaway broker: kill, clean stop, broker restart
- [x] 2.2 Add availability to every discovery message and reconnect on identity changes; verify a test over all entities
- [x] 2.3 Remove `mqtt_connected` from the state and point its entity to the availability topic; verify a retained state after a kill contains no claim
- [x] 2.4 Add `homeassistant.device_id` (D5) and the hint in `debug.sh`; verify that default discovery topics and ids are unchanged, and that two instances on one broker do not affect each other

## 3. Health entities

- [x] 3.1 Publish the health topic and the two new entities, and move the pipeline status to it (D3); verify topics, retain flags, repetition and `expire_after` against the throwaway broker
- [x] 3.2 Send one recovery notification after a stale one; verify a test with two stale episodes
- [x] 3.3 README: entities, thresholds, second instance, upgrade note, and automations for "problem for 10 minutes" and "unavailable for 10 minutes"; verify the YAML loads in Home Assistant or its config check

## 4. Dashboard

- [x] 4.1 Banner and reading age in the status fragment, all text in English (BL-55); verify template tests for each reason and a search for remaining German strings
- [x] 4.2 Shared connection script on every page (D7, BL-54); verify in a browser: stop and start, single failure, background tab, expired session
- [x] 4.3 Build id and reload behavior; verify a restart does not reload, an update reloads the dashboard, and unsaved editor text is kept
- [x] 4.4 Check the banners at 360 px and on a desktop in both themes; verify screenshots

## 5. Integration check

- [x] 5.1 Replay the October outage on a throwaway instance: endless rejections, then a killed service; verify that the broker messages show a problem and then `offline`
- [x] 5.2 Run unit, regression and integration tests and `ruff`; verify all pass
- [x] 5.3 Maintainer: update the instance that feeds Home Assistant and confirm existing entities kept their history and the new ones appear
