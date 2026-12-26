# Proposal

## Why

The shipped dial model is weak: on one real meter it gave a wrong value in 73 % of 1770 archived images. The calibrated mode reads the same images right, but a new user has to find it first. The maintainer decided that new installs start with it.

## What Changes

- The shipped `config.yaml` starts with `inference.arrows_mode: calibrated`. The default of a missing setting stays `model`, and no existing config is rewritten.
- The setup leads to the calibration: the page that ends it, and a note on Home until every dial is calibrated. The note says what can be wrong until then and how far the calibration is.
- The ROI page, the Calibration page and Home say when hardly any needle colour is found, because a value is read from any red print then.
- The Training page says that a dial model is not in use while the dials are read by the needle.
- README: section on the calibration, with measured quality, other needle colours and an upgrade note.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `configuration-storage`: what new installs start with, and that updates keep the config.
- `home-reading`: note about dials without a calibration or without a needle.
- `admin-pages`: the setup leads to the calibration; missing needle colour is reported.

## Assumptions

- **`docker-init.sh` is the only user of the shipped config, and copies it only if there is none.** Verified: search for `config_default`, and a test that runs the script.
- **A config without the setting reads with the model.** Verified with a test on the shipped config without this line.
- **Without a calibration the mode reads around the centre of the box.** Verified by running it: `calibrated_arrows.py` falls back per dial, the log warns, the web UI did not.
- **A needle covers more than 2 % of its box.** Measured on one meter: 10 to 15 %, and less than 1 % without the needle. Other meters: unverified. A wrong guess only shows a note.

## Out of Scope

- A new wizard, starting the calibration by itself, changes of the calibration or of any reading.
- A new reason for the problem sensor (see the risks in design.md).
- Needles without a hue (black, white, grey): they need a trained model.
- The one-shot mode. It reads the config it is given, and uses a calibration if there is one.

## Impact

- Code: `config.yaml`, `calibrated_arrows.py`, `calibration_session.py`, `position_utils.py`, `reading_view.py`, `watermeter_service.py` (wiring), `routes/{roi,calibration}.py`, templates, `roi-config.js`, `calibration.js`.
- API: `/api/roi/analog-preview` and `/api/calibration/status` get the field `no_needle`.
- MQTT, `/data` and the config schema: unchanged.
