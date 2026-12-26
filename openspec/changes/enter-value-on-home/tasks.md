# Tasks

Containers use names starting with `ev-`, ports 8005 to 8007 and their own image tag.

## 1. Skip MQTT (D1)

- [x] 1.1 Button, text and result in the step; verify settings, stored interval, refused save, typed broker, existing installs (`mqtt_connection_check.js`)
- [x] 1.2 End of the setup: entering the value first, a line about MQTT if it was skipped

## 2. Value on Home (D2, D3, D4)

- [x] 2.1 `meter-value.js` for Home and the Config page; suggestion in the view and in `/api/accepted-reading`
- [x] 2.2 Dialog with images and confirmation; verify text, focus, details and scroll position over several refreshes and newer readings
- [x] 2.3 Prefilled field on the Config page; verify that typed text stays (`meter_action_check.js`)

## 3. One sentence, one button (D5)

- [x] 3.1 Rejection reported once, details, advice given once; verify with the scenarios of `test_reading_view.py`
- [x] 3.2 One main action per page; verify in the browser

## 4. No false alarm (D6)

- [x] 4.1 Wait from the moment when readings are possible; verify a long setup, a skipped MQTT step and a saved setting (`test_health_service.py`)

## 5. Check of the whole

- [x] 5.1 Both tasks of the maintainer from start to end in the browser at 1280 and 360 px, light and dark; look at the screenshots
- [x] 5.2 README, backlog, findings in the review document
- [x] 5.3 Unit and regression tests with both package sets, ruff, `openspec validate --all --strict`
