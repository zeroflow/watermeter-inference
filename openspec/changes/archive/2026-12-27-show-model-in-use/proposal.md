# Proposal

## Why

With `inference.arrows_mode` `calibrated` or `opencv` the dials are read by their needles, and only the digit model is loaded. The app still calls the dial model in `inference.arrows_model` active: on the Training page and in Home Assistant. *Activate* on a dial model answers "is active now" although nothing reads with it. The maintainer took this for two loaded models. New installs start in this mode, so everybody sees it.

## What Changes

- "Active" means: reads at this moment. It comes from what is loaded, not from the paths in the config.
- The Training page says what reads the digits and what reads the dials. A model that is chosen in the config but does not read is marked as selected, not as active.
- While the needles are read, the button on a dial model is *Select*, and the message says that the model is not used yet and where to switch. The reading method never changes by itself.
- *Activate* says so if the model was saved but is refused.
- The Home Assistant sensor for the dials shows the reading method while no model reads them. Its id stays.
- "Find wrong labels" and the log no longer call the needle detection a model.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `model-files`: what "active" means, the answer of the API, when a model with damaged metadata can be deleted.
- `admin-pages`: what the Training page shows and what its buttons say and do.
- `ha-health-entities`: value of the two model sensors.

## Impact

- `inference.py`, `model_manager.py`, `start_models.py`, `watermeter_service.py`, `routes/models.py`, `training.js`, `explore.js`, `training.html`, `explore.html`, README.
- `GET /api/models`: `active_models.arrows` is `null` while the needles are read. Two new fields. The answer to activating gets one more field.
- Home Assistant: after the update, the sensor `active_arrows_model` changes from a model name to the method on installs that read the needles. Only an automation that compares this text notices it.
- No new setting. Nothing changes in `config.yaml`, `/data` or in any reading.

## Assumptions

- With a needle detector the dial model is not loaded (`_load_models` in `inference.py`).
- A missing or refused model is `None` in memory, and `refusals` has the reason only for a refused one (`_load_models`, `test_model_outputs.py`).
- The state for Home Assistant is sent after an accepted reading and after setting the value, not when a setting changes (`publish_to_mqtt` callers in `watermeter_service.py`).
- Home Assistant shows "unknown" for the text `None` of an MQTT sensor. Unverified here; `active_digits_model` could already be empty before.

## Out of Scope

- Loading of the models: it is right.
- Switching the reading method from the Training page.
- `DELETE /api/models/...` accepts every model, also the active one. Only the page protects it, as before.
- An unknown value of `inference.arrows_mode` is accepted without a note (BL-136). It is read as `model`, and the page now shows that.
- The Benchmark tests the files of a model and says nothing about what is in use. Home, Label, Calibration, the ROI page and the Config page name no active model wrongly.
