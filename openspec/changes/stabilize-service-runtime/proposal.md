# Proposal

## Why

Several known weaknesses can still stop readings or lose settings: a reset can be overwritten by a running reading, a hanging camera blocks all later readings, a crash while saving can destroy the configuration, and a password reference from the environment works in the connection test but not in the service. They were deferred from the GSD milestone (REL-01 to REL-04) or found in the code since.

## What Changes

- Reset and manual values wait for a running reading instead of racing with it.
- A reading has an overall time limit, and triggers do not pile up behind it.
- The rate history survives restarts.
- One reconnect mechanism for MQTT; an unreachable broker does not delay the start.
- Configuration is saved atomically and one save at a time.
- `${VARIABLE}` references work everywhere they are offered.
- Upload sizes and temporary results are limited.
- The image has a health check, logs are limited in the compose file, and a memory limit is documented.
- The debug container restarts after a host reboot when started in the background.
- Changed trigger settings apply at once, without a restart.
- A crash writes no core dump into the container, because it could contain passwords.

## Capabilities

### New Capabilities
- `reading-loop`: robustness of the reading cycle against hangs, races and restarts.
- `configuration-storage`: safe saving of the configuration and environment references.
- `container-runtime`: health check, resource use and restart behavior of the container.

### Modified Capabilities

None.

## Assumptions

- **Reset does not take the processing lock.** Verified in `reset_previous_value`. The MQTT reset already runs on the event loop, so the older note about a cross-thread race is outdated; the race with a running reading remains.
- **There is no overall limit for a reading.** Verified: only the `httpx` timeout is set, which limits single network operations.
- **Two reconnect mechanisms run in parallel.** Verified: `on_disconnect` starts its own loop, and paho's background loop also reconnects by itself.
- **Environment references are not resolved in the service.** Verified: `resolve_env_vars` is only called by the MQTT connection test, while the form suggests `${MQTT_USER}`. The password works only because `MQTT_PASSWORD` is read separately.
- **Configuration is written in place without a lock.** Verified in `save_config`.
- **A new `cyclic_interval` applies only after the current wait, and switching to `cyclic` needs a restart.** Verified in `scheduling.py` and `app.py`: only the start of the app calls `start_cyclic_loop`.

## Out of Scope

- Splitting large modules, a separate training container, reading history (BL-34) and MQTT over TLS (BL-37).
- Making `/health` fail when readings fail; `show-reading-health` covers that signal.

## Impact

- Code: `watermeter_service.py`, `image_pipeline.py`, `scheduling.py`, `mqtt_publisher.py`, `persistence.py`, `rate_tracker.py`, `config_utils.py`, `routes/{service,label,models}.py`.
- Deployment: `Dockerfile`, `docker-compose.yml`, `debug.sh`.
- `state.json` gains the rate history; older versions ignore it.
- Backlog: BL-28, BL-58, BL-61, BL-63, BL-87 (core dumps only; the cause of the crash stays open) and BL-93.
