# Tasks

Write each test first and see it fail. All values are invented. Containers use names starting with `ni-`, ports 8003 to 8007 and their own image tag.

## 1. Start models and the first value (U1, D1 to D3)

- [x] 1.1 `start_models.py`; verify with tests: files in `pretrained/` match the list, a copy with another name and without metadata is recognised, a model with the same name and size but other weights is not, missing file, changed file, dial model only with `arrows_mode: model`, no large file is read
- [x] 1.2 Refuse the first value in `plausibility.py` and wire it in the service; verify with whole sequences: 88.333 repeated, problem after 10 rejections and after the age limit, entered value, stored value after an update, change to an own model, reset, lost value, own model unchanged, training images still saved
- [x] 1.3 Texts for rejection, reset, lost value and before the first reading; verify that no text offers three agreeing readings while a start model is active, and that the old texts stay with an own model
- [x] 1.4 Note on Home, "Setup is complete", model list; verify with view, page and node tests, that status and health are the same with and without the note
- [x] 1.5 README: quick start, first value, upgrade note; verify the texts against the behaviour

## 2. MQTT connection (U2, D4, D5)

- [x] 2.1 `mqtt_login.py` and `/api/mqtt/test`; verify with the real client against small servers on the loopback interface: accepted, refused with and without a login, other refusals, web server, closed, silent, and that the event loop goes on
- [x] 2.2 `connection_problem` in `mqtt_publisher.py`; verify: refusal, broker off, lost, reconnect clears it, unusable settings, new settings, and that neither user name, password nor a broker URL with a login appears in it
- [x] 2.3 Reason on Home and in the MQTT step; verify with view, route and node tests
- [x] 2.4 README: MQTT test and connection reason; verify against the behaviour

## 3. Advice for a repeated misreading (U3, D6)

- [x] 3.1 New texts; verify: clear misread digit after an entered value, turning wheel, two possible values and that entering one really ends it, too high and too low readings, hint after 10 rejections
- [x] 3.2 README where it describes refused readings; verify against the behaviour

## 4. Check of the whole

- [x] 4.1 Unit, regression and export tests with the package versions of CI, ruff, black on changed files, `openspec validate`
- [x] 4.2 `scripts/dashboard_health_check.py`, `scripts/health_check.py` and `oneshot_test.sh` with the own image
- [x] 4.3 Browser at 360 and 1280 px, light and dark, with a broker that needs a login: the walk of U1 to U3 from the first start on, an existing install on a start model with a stored value, and an own model

## 5. Start models do not move the value (review of U1, D7)

- [x] 5.1 `start_model_guard.py`, wired in `plausibility.py`; verify with sequences on a fake clock: two days of the same misreading (one low, one high, tens, hundreds; three intervals; limits shipped, loose and off), use meanwhile, passing the value, restart, unknown age, downtime, rollover, meter without dials, single mistake, normal use, small correction, own model unchanged
- [x] 5.2 Finding on Home, and the note asks for the value only if there is none; verify with view and page tests and in the browser
- [x] 5.3 README with upgrade note; both package sets, ruff, health scripts and one-shot mode again
