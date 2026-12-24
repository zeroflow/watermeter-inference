# Design

## Context

See proposal.md for motivation. `_derive_pipeline_status` in `watermeter_service.py` already derives OK, DEGRADED, REJECTED, FAILED and STALE, but only after a reading or a page view. The MQTT payload is published for accepted and rejected readings, but not when the camera, the alignment or the recognition fails. While a reading runs, the derived status falls back to OK, which would make a timer-based signal flap. Protocol facts used below were checked in the paho and Home Assistant docs:

- The Will must be set before connecting, and is not sent on a clean disconnect.
- With a retained availability topic, Home Assistant restores the right state after its own restart.

## Goals / Non-Goals

**Goals:** health is computed in one pure function and pushed on a timer, so a missing reading is noticed.

**Non-Goals:** changing how readings are accepted or rejected.

## Decisions

### D1: Pure `health.evaluate()`
Input: a snapshot of the state, the thresholds, the current time and the start time. Output: a small dataclass (problem, reason code, text, last good reading, age). It takes no lock and does no I/O, so it can run on a timer while a reading hangs. While a reading runs, the pipeline status of the previous one is kept.

Reasons in order of priority: setup incomplete, STALE, FAILED, repeated rejections, reading too old. The time of the last good reading comes from `last_update_time`. A manual value counts as accepted; after a reset the age counts from the reset. The start-up grace period is 5 minutes, because every start triggers a reading at once. `harden-behind-auth` adds the reason for a refused camera address.

### D2: Three triggers
Health is evaluated after every reading, every 60 seconds, and on connect. The timer lives in `scheduling.py` as an optional third loop.

### D3: Topics
- `<publish_topic>/availability`: `online` or `offline`, retained, also used as the Will.
- `<publish_topic>/health`: JSON with the health result, retained, repeated every 60 s.

Existing sensors get the availability topic in their discovery message. New entities read the health topic. The problem sensor has `expire_after: 300`.

The existing pipeline status entity keeps its id and moves to the health topic.

Alternative: put health into the main state message. Rejected, because resending that message on a timer would touch the water usage entity.

### D4: Connection sequence
Set the Will, connect, and on connect publish discovery, health and then `online`. On stop, publish `offline`, wait up to 2 seconds for delivery, then disconnect and stop the loop. `reload_config` reconnects when the client id, publish topic or device id changes, because the Will is fixed at connect time. Switching publishing off or on also reconnects; the disconnect sends `offline`.

While publishing is off, the service sets no Will and publishes nothing on the availability topic. A debug instance with publishing off and default topics would otherwise mark the real instance offline.

### D5: Identity
New key `homeassistant.device_id`, default `watermeter_ai`, which keeps all existing entity ids. It replaces the fixed text in the device identifier, unique ids and discovery topics. `debug.sh` prints a hint when the debug config uses the default identity, but does not change it, because that instance may be the one in use.

### D6: Config
New optional section `health`, with schema entries in `CONFIG_SCHEMA`:

| Key | Default | Absent |
|---|---|---|
| `max_reading_age_minutes` | automatic by trigger mode | automatic |
| `max_consecutive_rejections` | 10 | 10 |

The default of 10 is above `reanchor_after` (6), so a gap that heals itself does not raise an alarm.

### D7: Browser side
- The banner is part of the polled status fragment.
- A small shared script checks `/health` every 15 seconds on every page. Three failures in a row show the banner. It checks at once when the tab becomes visible.
- `/health` gains a build id, a hash of the templates and static files computed at start. A restart with the same version therefore does not reload pages. The dashboard reloads itself; other pages show a notice.

## Risks / Trade-offs

- [A single failed fetch turns the problem sensor on briefly] → Intended, the state is true. The README automations wait 10 minutes before alerting.
- [Entities stay unavailable because `online` was missed] → `online` is retained and repeated with the health message.
- [Two instances with the same publish topic or MQTT client id] → Not solvable by the app; the README lists the settings for a second instance.
- [Users read `mqtt_connected` from the raw message] → Upgrade note in the README.

## Migration Plan

Discovery messages are updated on the first connect; entity ids and history stay. After a rollback, the old version overwrites the discovery messages without availability. The two new entities then remain as orphans until deleted in Home Assistant; the README says so.
