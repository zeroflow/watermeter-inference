# Proposal

## Why

The web UI hides its one important number behind a purple gradient, emoji, nested cards and several competing states: "OK" and "WARNING" can appear together, and a warning reads `analog_1/analog_2 inconsistent (0.37)`. The style guide "Zählwerk" (2026-12-24) defines a UI modelled on the meter itself. This change applies it to every page, before the usability review in `review-production-readiness`.

## What Changes

- **Look:** one set of colour, type and spacing tokens for light and dark, B612 fonts served by the app, Lucide icons. No gradients, no emoji, no red or green for states.
- **Home:** the reading appears as meter rollers, each with its camera crop and raw value below. One status line with exactly one state replaces the badge, banner, warnings box and comparison box. It says what is wrong, whether the value counts and what to do.
- **Home shows the accepted value.** Today a rejected reading replaces the large number. In future the rollers keep the accepted value, and the status line names the rejected one.
- **Label:** a keypad next to the image. One press saves a digit, two presses save a dial. Undo and Skip are new; deleting an image can be undone too.
- **Training:** both charts share one style, NAN is listed outside the digit scale, small classes are marked.
- **ROI:** the camera image is the page, the steps are a narrow list beside it, and the age of the reference image is shown.
- **Config:** settings first, then `config.yaml`, then "Correct the reading" (formerly "Danger Zone"). Decimal fields accept point and comma.
- **Navigation:** theme and logout move to the Account page.
- The auto-refresh checkbox on Home becomes an interval setting on the Config page.

Nothing here is breaking: MQTT topics and payloads, existing API responses, config and `/data` stay valid. The API only gains fields and endpoints.

## Capabilities

### New Capabilities
- `visual-language`: look, type, numbers, time, wording and accessibility rules for all pages.
- `home-reading`: the register, its evidence and the single status line.
- `image-labelling`: direct entry, skip and undo while labelling.
- `admin-pages`: layout and behaviour of Training, ROI, Calibration and Config.

### Modified Capabilities
- `dashboard-health`: the health banner becomes the fault state of the status line; a lost connection takes precedence over it.
- `reading-loop`: a value that waits for a confirmation survives a broker outage and is not adopted by a restart.
- `browser-hardening`: the content security policy no longer allows inline scripts.
- `admin-auth`: logout is reached through the Account page instead of a button on every page.

## Assumptions

- **A rejected reading replaces the large number today.** Verified: `process_reading` sets `current_state["total_value"] = total_value` in the rejection branch (`watermeter_service.py`).
- **The magnifier buttons do not enlarge anything.** Verified: they submit the crop for training (`status_fragment.html`, `dashboard.js`). The style guide drops them as magnifiers, so the function moves into the enlarged view.
- **"Getting started" on Training is more than a text.** Verified: it contains the ZIP upload and the synthetic data generator. They must stay reachable when data exists.
- **The number of digits and dials varies.** Verified: the ROI page allows 1 to 6 of each. The style guide's CSS is fixed to 3 and 4.
- **`dashboard.auto_refresh_interval` exists but has no effect.** Verified: it is in the schema and the shipped config, but only `dashboard.html` sets the interval, fixed at 5 s.
- **Deleting a labelled or unusable image is final today.** Verified in `routes/label.py`; submitting also deletes the helper image of the next dial.
- **The B612 fonts can be shipped.** Verified: OFL-1.1, four Latin WOFF2 files, about 72 KB together.
- **50 images per class is a useful minimum.** Unverified. The style guide asks for a fixed minimum without naming one.

## Out of Scope

- Consumption history on Home. It needs stored readings (BL-34).
- A dial picker for arrow labels (BL-68), multiple meters (BL-69), optional markers (BL-82).
- Serving the Monaco editor locally (BL-56).
- A translated UI. It stays English.
- Changing warnings in MQTT, logs and the existing API fields.

## Dependencies

Starts after `harden-behind-auth` is finished. That change still edits the dashboard and config templates, serves htmx locally, adds the content security policy and adds the plain text fallback of the config editor.

## Impact

- Code: all files in `watermeter/templates/` and most in `watermeter/static/`; `routes/{pages,label,config,roi}.py`; `position_utils.py` and `watermeter_service.py` (structured findings next to the existing notes); a new view module for Home.
- Config: `dashboard.auto_refresh_interval` takes effect.
- Assets: B612 and B612 Mono (OFL-1.1), Lucide icons (ISC), with their licences.
- Tests: `test_status_fragment.py`, `test_auth_nav.py`, `test_calibration_page.py` and `scripts/dashboard_health_check.py` check old markup and are adapted.
- Docs: README text and screenshot, `docs/design/`, `backlog.md` (BL-65, BL-72, BL-73).
