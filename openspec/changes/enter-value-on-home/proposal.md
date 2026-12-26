# Proposal

## Why

The maintainer did two main tasks of the readiness review without help (task 3.3) and completed neither.

- **First setup.** Camera, markers, digits and dials took under two minutes. Then nothing said that the MQTT step can be left out, so "Setup is complete" never appeared. Home showed seven blocks of text, five of them nearly the same, and "No reading was accepted for 36 min", although no reading had been possible for most of that time. No value was entered.
- **Wrong value.** The stored value was 1 m³ too high and the right readings were rejected. The difference was noticed, but not what to do: the same rejection was reported three times, partly in log language, and "set it on the Config page" led nowhere.

## What Changes

- The MQTT step can be skipped. The app then reads at the fixed interval and sends nothing to Home Assistant.
- The value is entered on Home, in a dialog with the images of the last reading, when there is no value or a reading was rejected. The Config page keeps its form.
- The field is prefilled with the last complete reading if it was rejected, otherwise with the stored value. The dialog asks to compare every digit. Saving sets the value; only the Config page asks once more.
- Home says in one sentence what is wrong, with one main button beside it. A rejection is reported once, and findings about single positions move to "Details of the last reading" while no reading counts.
- Without a value, the time without an accepted reading counts from the moment when readings became possible.
- The end of the setup names entering the value as the next step.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `home-reading`: action beside the status, the value on Home, details, refresh while typing.
- `admin-pages`: skipping MQTT, next step after the setup, prefilled correction.
- `reading-health`: start of the wait for a reading.
- `mqtt-connection`: an app without a broker.
- `reading-value`: where the first value is asked for.

## Impact

- `reading_view.py`, `health.py`, `meter_state.py`, `watermeter_service.py`, `routes/service.py`, `routes/pages.py`, the templates and scripts of Home, ROI and Config page, `meter-value.js` (new), README.
- `GET /api/accepted-reading` gets two more fields. No new setting, no new dependency.
- Existing installs: nothing changes in `config.yaml` or `/data`. Only *Skip MQTT* changes settings, and it is only offered while the step is open.

## Assumptions

- `trigger.mode` is `mqtt` and the broker a placeholder in the shipped `config.yaml` (file).
- With `homeassistant.enabled: false` nothing is published, and with a placeholder broker Home does not complain about the connection (tests of the MQTT finding).
- htmx 1.9 replaces only the content of `#reading`; everything outside keeps text and focus (browser check).

## Out of Scope

- The texts for a camera that is down, and the limit of the reading age as a setting (BL-131, BL-132).
- The other stumbling blocks of the setup (BL-130).
- Better start models.
