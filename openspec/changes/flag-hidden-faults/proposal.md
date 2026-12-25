# Proposal

## Why

The reliability review found eight faults (F2 to F9) that Home Assistant does not see, or that stop the service. Two are blockers: the alignment switches itself off when the reference image is missing, and a camera that keeps sending an old picture counts as current. In both cases a wrong or frozen value is shown with "problem" off.

## What Changes

- Alignment that is configured but cannot run stops the readings and says how to repair it. Installs that never needed a reference image stay as they are.
- A camera that sends the same image for longer than the age limit is reported as a problem.
- A repeated image confirms nothing: it does not count when a value waits for further agreeing readings, nor as a further rejection.
- The age of a reading no longer depends on the clock of the host while the service runs.
- A value that cannot be stored is reported as a problem. Setting or resetting the value then answers with the error instead of "success".
- The config editor refuses settings that the service cannot use. If an existing file has one, the service starts with the default and names the setting.
- Damaged statistics files are put aside, and the service starts.
- Errors while saving training images no longer end a reading.
- Recognition runs beside the web UI and has a time limit. If it hangs, the problem is published and the process ends once, so that the restart policy of the container can help.

No new settings. Configuration and `/data` need no edits. Two situations that were silent until now show a problem after the update: a missing or damaged reference image, and a camera that takes pictures less often than the age limit. Both get an upgrade note.

## Capabilities

### New Capabilities

None.

### Modified Capabilities
- `reading-health`: problems for a repeated image and for a value that is not stored; age independent of the clock.
- `reading-loop`: a repeated image confirms nothing; alignment never switches itself off; manual value and reset report a storage error; statistics and training images cannot stop readings; time limit for the recognition.
- `configuration-storage`: unusable settings are refused on saving and replaced by the default at the start.
- `container-runtime`: restart after a hanging recognition; clear message for an unreadable configuration.

## Assumptions

- **`publish-correct-readings` is implemented before this change.** Decided. This plan builds on its result; where it matters is listed in design.md, D9. Alignment and configuration do not depend on it.
- **A reference image exists after the normal setup.** Verified: `POST /api/roi/image-source` and `/api/roi/fetch-image` store it, and Home redirects to the setup without it (`routes/pages.py`).
- **The shipped `config.yaml` sets `alignment.method: features`, without markers and regions.** Verified. Without the key the method is `template`. A fresh install stops earlier, because no digit regions exist.
- **Two pictures of a live camera are never identical.** Verified on 875 archived frames of one camera, taken once a minute over about 15 hours: all different. Other cameras: unverified.
- **AI-on-the-edge takes a picture every 5 minutes by default.** Its parameter page says so. `alg.jpg` is "the last aligned image", not a live picture. That the old image stays when its flow stops is likely from its code, but not documented and not tested.
- **OpenVINO lets other threads run during a recognition.** Verified on the CPU: the event loop was delayed by 1 ms at most. GPU: unverified.
- **No real hang of the recognition was ever seen.** The review injected it.
- **Published configs have no unusable values.** Verified on all 43 committed versions of `config.yaml` that can be read, the test config and one real one: the schema reports only unknown keys, never a wrong type.

## Out of Scope

- F1 and everything about how a value is formed, accepted and published, including a damaged `state.json`: change `publish-correct-readings`.
- F10 to F17, F19 and F20, which go to the backlog. F18 is solved on the way (design.md, D3).
- Restarting for other hangs than the recognition.
- A web UI for a `config.yaml` that is not valid YAML.

## Impact

- Code: `image_pipeline.py`, `health.py`, `watermeter_service.py`, `persistence.py`, `metrics.py`, `data_collector.py`, `low_confidence_capture.py`, `config_utils.py`, `inference.py`, `plausibility.py`, `confirmation.py`, `correction.py`, `app.py`, `routes/{roi,service,config}.py`, `config-editor.js`; new modules for the check of the settings, for repeated images, for saving training images and for the recognition thread.
- MQTT: two new values of `reason` in the health message, `image_repeated` and `value_not_stored`. No new entities or topics.
- API: `/api/set-value` and `/api/reset` can answer 500.
- Docs: README (health table, upgrade note), `DOCKER.md` (health check, troubleshooting), `backlog.md`.
- Test setups: the camera stubs of `debug_clean.sh` and `scripts/health_check.py` send different bytes for each request, like a live camera.
