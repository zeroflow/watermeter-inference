# Tasks

Containers use names starting with `mu-`, ports 8005 to 8007 and their own image tag. The trial on 8002 is not touched.

## 1. What reads (D1, D7)

- [x] 1.1 `reader()` in `inference.py`: method and model per type; log line. Verify for the three modes, a refused model, a missing file, an unknown mode, and a reload that fails because a recognition hangs (`test_model_in_use.py`)
- [x] 1.2 `get_configured_model`; `active_models`, `configured_models` and `readers` in `GET /api/models`; `in_use` and message of activating. Verify each case with route tests, also that `arrows_mode` stays unchanged and that no path is in an answer
- [x] 1.3 An unknown mode counts as `model` for the start model notes; verify in `test_start_models.py`
- [x] 1.4 README: section Model Files, API list

## 2. Pages (D2 to D5, D8)

- [x] 2.1 Training page: line above the list, sentence about the needles, states, buttons, messages. Verify in `model_list_check.js` for every row of the table in D2; keyboard focus after *Select* in the browser (4.1)
- [x] 2.2 Texts of "Find wrong labels" in `explore.js` and `explore.html`; verify that they name no model
- [x] 2.3 README: selecting and deleting a dial model while the needles are read

## 3. Home Assistant (D6)

- [x] 3.1 Both sensors from the inference service. Verify the text in the three modes, that ids, names and topics are unchanged (`test_mqtt_availability.py`, `test_model_in_use.py`), and that the method names match the ROI page
- [x] 3.2 README: upgrade note

## 4. Check of the whole

- [ ] 4.1 Throwaway container in the browser at 1280 and 360 px, light and dark: calibrated, needle colour, trained model, refused model; select, switch, activate, delete; look at the screenshots
- [ ] 4.2 Unit and regression tests, ruff, `openspec validate --all --strict`
