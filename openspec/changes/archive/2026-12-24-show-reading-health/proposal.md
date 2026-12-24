# Proposal

## Why

The core promise is that a value is current or visibly flagged. In October 2026 the published value stayed frozen for two weeks: the service was down, then rejected every reading after its restart, then was down again. Home Assistant showed the old value all along as if nothing had happened. This change makes both cases visible in Home Assistant and on the dashboard. It combines GSD Phases 3 and 4 (HAV-01 to HAV-10, DASH-01 to DASH-05), because both must use the same definition of health.

## What Changes

- One health definition decides whether the reading can be trusted, and why not.
- Home Assistant marks all entities unavailable when the service stops, crashes or loses the broker.
- New Home Assistant entities: problem and last good reading. The existing pipeline status entity now follows the health message, so it also changes when no reading is published.
- A recovery notification follows a stale notification.
- The dashboard shows a banner with a plain reason and the age of the reading, in English.
- Every page shows when the connection to the server is lost, and recovers by itself.
- Two instances on one broker can be kept fully separate.
- **BREAKING**: the field `mqtt_connected` is removed from the published state, because a retained message cannot know whether the service is alive. The entity stays and follows the availability topic.

## Capabilities

### New Capabilities
- `reading-health`: when a reading counts as trustworthy, and the reasons when it does not.
- `ha-health-entities`: availability, problem and status entities in Home Assistant.
- `dashboard-health`: health banner, reading age, connection loss and update handling in the browser.

### Modified Capabilities

None.

## Assumptions

- **No availability topic or Will exists today.** Verified: `mqtt_publisher.py` contains neither.
- **`mqtt_connected` is always published as true and retained.** Verified in `publish_to_mqtt`.
- **A pipeline status entity exists already**, but it only changes when a reading is accepted or rejected, not when the camera or the alignment fails. Verified in `process_reading`.
- **All instances share the same Home Assistant identity.** Verified: the device identifier and discovery topics use the fixed `watermeter_ai`.
- **The dashboard mixes German and English.** Verified in `status_fragment.html` and `dashboard.js`.
- **A 12-hour limit suits installs that read only on MQTT triggers.** Unverified. It depends on the sender's schedule, so it is configurable.

## Out of Scope

- Push or email alerts from the app; Home Assistant automations do that.
- Making `/health` report failures to Docker (BL-41). It stays a simple check that the process answers.
- Reading history and charts (BL-34).

## Impact

- Code: new health module, `mqtt_publisher.py`, `watermeter_service.py`, `scheduling.py`, `routes/{health,pages,service}.py`, dashboard templates and scripts.
- Config: new section `health`, new key `homeassistant.device_id`.
- Home Assistant: two new entities; existing entity ids stay the same.
- Docs: README section with automation examples, `backlog.md` (BL-54, BL-55).
