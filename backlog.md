# Backlog

Format: `BL-{id}` | status: `idea` → `planned` → `in-progress` → `done`

Next ID: BL-152

See `backlog_archiv.md` for completed items (BL-01 through BL-25).

---

## P1 — Critical

- **BL-26** `done` — **Paho-MQTT v2 API migration**: code uses v1 API (`mqtt.Client(client_id=...)`) but v2 is installed; runs on deprecated compat layer that breaks in v3
  - Add `CallbackAPIVersion` parameter, update callback signatures (5 args)
  - Wire up MQTT authentication (username/password) — `docker-compose.yml` mentions env vars but code never reads them
  - **Ref**: `watermeter_service.py:2293`, `requirements-docker.txt:15`
  - **Effort**: S

- **BL-27** `done` — **Config editor does not reload service**: saving config via editor only writes to disk, in-memory config is not updated until container restart
  - Plausibility thresholds, trigger mode, MQTT settings, confidence thresholds, correction rules — all stale until restart
  - ROI/model routes reload properly, general config editor does not
  - **Ref**: `routes/config.py:72-75` vs `routes/models.py:117-127`
  - **Effort**: M

- **BL-48** `done` — **HTTP API authentication**: all write endpoints (config save, model delete, training start, set-value) accept unauthenticated requests from any LAN host. `/api/config` returns plaintext MQTT credentials. Combined with `0.0.0.0` binding, full control from any host on the network. Done 2026-12-24: one admin login covers all pages and endpoints except `/health` (`openspec/specs/admin-auth/spec.md`), and stored credentials are never returned.
  - HTTP Basic Auth as minimum; token-based or session auth as stretch goal
  - **Persona**: Priya, Dave, Marcus, Sam (4 personas) — unanimous Must-Fix
  - **Ref**: all write routes, `routes/config.py` (credential exposure)
  - **Effort**: L

- **BL-49** `done` — **Fix placeholder git URL in README**: `git clone <repository-url>` is a literal placeholder in Quick Start. Four personas independently flagged this as first point of failure.
  - Replace with actual Gitea URL or GitHub mirror URL
  - **Persona**: Klaus, Priya, Sam, Linda
  - **Effort**: S

- **BL-50** `done` — **Hardware requirements documentation**: never states that an AI-on-the-edge ESP32-CAM (or compatible IP camera) is required, that the stack is Intel x86-64 only, or what minimum CPU/RAM is needed.
  - Add "What You Need" section before Quick Start: camera hardware, x86-64 requirement, min specs, pre-trained models ship included
  - **Persona**: Klaus, Linda, Yuki, Priya, Maya, Alex (6 personas)
  - **Effort**: S

- **BL-51** `idea` — **Offline/demo mode**: setup requires a live camera feed; no way to evaluate, develop, or test against static images without hand-editing config.
  - Add demo mode with bundled test images; allow `file://` or directory-based image source
  - **Persona**: Priya, Sam, Alex, Jordan (4 personas)
  - **Effort**: L

## P2 — Important

- **BL-28** `done` — **Persist rate history across restarts**: `rate_history` is in-memory only, lost on container restart
  - First readings after restart can't validate by rate, leak detection blind until N readings accumulate, correction engine's expected-range signal unavailable
  - Extend `StateStore` (persistence.py) to include rate_history
  - Done in `stabilize-service-runtime`: `rate_history` in `state.json`, entries that do not fit the stored value are ignored on load
  - **Ref**: `persistence.py:26-28`, `watermeter_service.py:289`
  - **Effort**: S

- **BL-29** `done` — **Use label hint in labeling UI**: BL-03 mislabel rework encodes `_label=X` in filenames, labeling UI now parses and pre-fills it
  - Parse `_label=` pattern in `/api/label/next-image`, pass to frontend, pre-fill suggestion
  - **Ref**: `routes/models.py:558` (encoding), `routes/label.py:38-89` (no parsing)
  - **Effort**: S

- **BL-30** `done` — **WatermeterService god object refactoring**: 2352 lines → 1206 lines (all 4 phases complete)
  - Phase 1: image_pipeline, low_confidence, scheduling, position_utils extracted
  - Phase 2: rate_tracker, leak_detector, plausibility extracted
  - Phase 3: confirmation.py (ConfirmationManager), mqtt_publisher.py (MqttPublisher, _HA_ENTITIES), meter_state.py (MeterState) extracted
  - Phase 4: correction.py (CorrectionEngine, 6 methods: `_get_ordered_position_ids`, `_estimate_expected_range`, `_recalculate_with_replacement`, `_check_consistency_improvement`, `_check_cross_arrow_consistency`, `correct_predictions`) extracted
  - Remaining on service: process_reading, run_inference, calculate_total, manual control (set_manual_value, toggle_ha_publish, reset_previous_value), and thin delegation wrappers to all extracted components
  - **Effort**: XL

- **BL-31** `idea` — **Missing HTTP-level API tests**: 11 endpoints without HTTP-layer tests
  - `POST /api/set-value`, `POST /api/toggle-ha-publish`, `POST /api/submit-training`, `POST /api/models/{type}/{id}/activate`, `POST /api/models/{type}/{id}/archive`, `GET /api/models/{type}/{id}/logs`, `GET /api/status/html`, `POST /api/training-data/dedup`, `GET /api/training/progress/{job_id}`, `DELETE /api/training/queue/{index}`
  - **Ref**: `docs/tasks/2026_02_15_BL16_TestAudit_API.md:790-801`
  - **Effort**: L

- **BL-32** `idea` — **Correction engine does not work with regression models**: `Regressor.predict_detailed()` returns only single entry, so correction engine has zero alternatives and silently skips all arrow positions
  - Generate synthetic alternatives by perturbing regression output (+/- 1 dial position)
  - **Ref**: `inference.py:108-115`, deferred in `docs/tasks/2026_02_14_BL08_ArrowRegression.md:1246-1249`
  - **Effort**: M

- **BL-33** `done` — **Regression confidence heuristic is semantically incorrect**: `abs(sigmoid_val - 0.5) * 2.0` conflates output magnitude with uncertainty; position 5.0 always reports low confidence regardless of actual model certainty. Affects every regression prediction. Done 2026-12-25: the confidence is how little the result moves between slightly shifted copies of the image (`dial_confidence.py`), without retraining.
  - Better approaches: MC Dropout, learned calibration, or ensemble variance
  - **Persona**: Alex (ML Engineer), Yuki (Edge Engineer) — flagged as Must-Fix
  - **Ref**: `inference.py:100-104`, noted in `docs/tasks/2026_02_14_BL08_ArrowRegression.md:1240`
  - **Effort**: M

- **BL-52** `idea` — **CONTRIBUTING.md + PR process documentation**: external contributors have no guidance on code style, test expectations, or review process. Backlog is rich but on-ramp is missing.
  - **Persona**: Sam (OSS Contributor), Priya (IoT Startup Dev)
  - **Effort**: S

- **BL-53** `done` — **Rate limiting on compute-heavy endpoints**: `/api/training/start`, `/api/synthetic/generate`, `/api/trigger` can be called without throttle. A single curl loop can saturate CPU and OOM the host. Done 2026-12-24: `job_guard.py` refuses a second run (409) and rapid repeats (429) of these actions and of the mislabel scan; the training queue holds at most 200 waiting jobs.
  - Simple token bucket or cooldown timer per endpoint
  - **Persona**: Dave (Security), Priya (IoT Startup Dev)
  - **Effort**: M

- **BL-54** `done` — **HTMX error/reconnect banner**: if server becomes unreachable, dashboard stops updating with no visible indication. Users see stale data and assume system is working. Done 2026-12-24: `static/connection.js` checks `/health` on every page and shows a banner after three failures.
  - Add `htmx:sendError` handler showing "Dashboard offline — retrying..." banner
  - **Persona**: Maya (UX), Marcus (DevOps)
  - **Effort**: S

- **BL-55** `done` — **Remove German-language strings from JS**: `'Auto-refresh aktiviert'` in console, `'Fehler beim Einreichen'` shown to users on error. Breaks the English UI for non-German speakers. Done 2026-12-24: all UI text is English; a unit test guards it.
  - **Persona**: Maya (UX)
  - **Effort**: S

- **BL-56** `idea` — **Bundle Monaco editor locally**: Monaco loaded from CDN fails silently in LAN-only deployments. Config editor is a key feature that breaks entirely without internet — which is the expected deployment environment. Partly covered 2026-12-24: without the CDN the page falls back to a plain text field that can load, validate and save. Open: highlighting and completion without internet.
  - Self-host Monaco JS/CSS or fall back to plain textarea
  - **Persona**: Maya (UX), Klaus (HA Hobbyist)
  - **Effort**: M

- **BL-57** `idea` — **Async mislabel scan with job queue**: mislabel scan is synchronous and unbounded — blocks the API thread on large datasets. Scales poorly; thousands of images will timeout or hang the UI. Partly covered 2026-12-24: the scan runs in a worker thread and no longer blocks the app. Open: progress and a result that survives a closed page.
  - Run as background task with progress polling (like training jobs)
  - **Persona**: Jordan (Data Scientist), Alex (ML Engineer)
  - **Effort**: M

- **BL-58** `done` — **Docker resource limits**: training and inference share one container with no memory ceiling. A training job can OOM the host and take down inference. Done 2026-12-24: tested memory limits per model size in `DOCKER.md`, and a commented `mem_limit` in the compose file. It is not on by default, because it could stop trainings that work today.
  - Add `mem_limit` and `cpus` to docker-compose; document recommended values
  - **Persona**: Marcus (DevOps), Dave (Security)
  - **Effort**: S

- **BL-59** `done` — **Fix hardcoded path in debug.sh**: the HF cache path was hardcoded to one user's home; other developers got silent bind-mount failure, re-downloading model weights on every container start.
  - Use `$HOME/.cache/huggingface` or `${HF_HOME:-$HOME/.cache/huggingface}`
  - **Ref**: `debug.sh`
  - **Persona**: Marcus (DevOps), Sam (OSS Contributor)
  - **Effort**: S

- **BL-60** `done` (superseded: aiote section removed) — **Rename `aiote` to `camera` in config and UI**: "aiote" is an abbreviation of the upstream project name that no user recognizes. Four personas were confused by it.
  - Rename config section, update all references, keep backward-compat alias during transition
  - **Persona**: Klaus, Priya, Linda, Maya (4 personas)
  - **Effort**: M

- **BL-61** `done` — **Add HEALTHCHECK to Dockerfile**: only compose deployments get health checks. Raw `docker run`, Kubernetes, and other orchestrators see no health metadata. Done 2026-12-24: the image has the only definition, the one in the compose file is gone. Kubernetes ignores it and needs its own probe on `/health`.
  - Add `HEALTHCHECK CMD curl -f http://localhost:5000/health || exit 1`
  - **Persona**: Marcus (DevOps)
  - **Effort**: S

- **BL-62** `done` — **CORS policy + security headers**: no X-Frame-Options or CSP headers. Clickjacking via iframe possible; injected scripts would execute. No HTTPS means credentials travel in cleartext. Done 2026-12-24: `security_headers.py` adds a CSP with `frame-ancestors` (which replaces X-Frame-Options), `nosniff` and a referrer policy to every response. There is no CORS middleware on purpose, so browsers keep other sites from reading answers. HTTPS stays the job of a reverse proxy (README, Authentication).
  - Add CORS middleware, CSP header, X-Frame-Options
  - **Persona**: Dave (Security)
  - **Effort**: S

- **BL-63** `done` — **Log rotation in docker-compose**: long-running instances accumulate unbounded stdout logs. `json-file` driver with `max-size`/`max-file` should be the default. Done 2026-12-24: 3 files of 10 MB.
  - **Persona**: Marcus (DevOps)
  - **Effort**: S

## P3 — Nice to Have

- **BL-34** `idea` — **Readings history / trend view**: dashboard shows only most recent reading, no history or consumption trends
  - SQLite-backed history + simple chart on dashboard for standalone users (not everyone has HA)
  - **Effort**: L

- **BL-35** `idea` — **Training data export/backup**: upload via ZIP exists, but no download/backup of current ground truth
  - "Download training data" button on training page as simple backup mechanism
  - **Ref**: `routes/training.py:298-401` (upload exists, no download)
  - **Effort**: M

- **BL-36** `done` — **CI: include regression tests**: CI only runs `tests/unit/`, skips `tests/regression/`
  - Regression tests validate important invariants (config comment preservation, NaN class labels)
  - **Ref**: `.gitea/workflows/ci.yml:43`
  - **Effort**: S

- **BL-37** `idea` — **MQTT TLS + auth support**: no TLS, no authentication — fine locally, problematic for remote brokers
  - Add config fields for TLS certs, username, password; wire env vars from docker-compose
  - **Ref**: `watermeter_service.py:2278-2306`, `docker-compose.yml:42-44`
  - **Effort**: S

- **BL-38** `idea` — **Remove deprecated Docker Compose `version` key**: `version: '3.8'` is deprecated in Compose v2, causes warnings
  - **Ref**: `docker-compose.yml:1`
  - **Effort**: S

- **BL-39** `idea` — **Inference: temp files → in-memory buffers**: `run_inference()` writes each image to temp file, then reads back via `cv2.imread()` — unnecessary disk I/O for 7+ images per cycle
  - Preprocessing could accept bytes directly
  - **Ref**: `watermeter_service.py:623-675`, `inference.py:22-30`
  - **Effort**: M

- **BL-40** `idea` — **Multi-model ensemble** (deferred from BL-05): combine regression + classification models for better accuracy
  - Running 1.0 + 0.5 + 0.1 step models — deferred as "too expensive for now"
  - **Ref**: `backlog_archiv.md` BL-05
  - **Effort**: XL

- **BL-41** `idea` — **Deeper health check**: `/health` always returns 200 OK regardless of MQTT state, model availability, or inference failures. Orchestrators report healthy when service is non-functional.
  - Add degraded states for monitoring/alerting: models loaded, camera reachable, last reading success
  - **Persona**: Marcus (DevOps), Dave (Security) — flagged as Must-Fix
  - **Ref**: `routes/service.py:215-229`
  - **Effort**: S

- **BL-64** `idea` — **INT8 quantization export path**: 2-4x inference speedup on CPU, mandatory for peak iGPU throughput. OpenVINO supports it natively.
  - Add INT8 calibration step after training using representative dataset
  - **Persona**: Yuki (Edge Engineer)
  - **Effort**: M

- **BL-65** `idea` — **Class balance visualization + confidence histograms**: guide labeling effort and reveal which classes need more data. Partly covered 2026-12-25: the Training page shows the images per digit and dial value as bars and marks classes with fewer than 50 images. Open: confidence histograms.
  - Confidence histograms need the confidence of each reading over time, or a run of the active model over the labelled images; neither is stored today
  - **Persona**: Jordan (Data Scientist)
  - **Effort**: M

- **BL-66** `idea` — **Per-class accuracy / confusion matrix in benchmarks**: aggregate accuracy hides systematic failures (e.g., "1" vs "7" confusion).
  - Add per-class breakdown and confusion matrix to benchmark results
  - **Persona**: Alex (ML Engineer), Jordan (Data Scientist)
  - **Effort**: M

- **BL-67** `idea` — **ONNX Runtime backend for ARM deployments**: ONNX files are already exported but unused. Would unlock Raspberry Pi, Jetson, and non-Intel platforms.
  - Add ONNX Runtime as alternative inference backend alongside OpenVINO
  - **Persona**: Yuki (Edge Engineer), Priya (IoT Startup Dev)
  - **Effort**: L

- **BL-68** `idea` — **Radial dial selector for arrow labeling**: typing "6.3" is error-prone for a 100-class problem. A visual click-to-set widget would reduce labeling errors.
  - SVG or canvas-based dial picker for arrow label input
  - **Persona**: Jordan (Data Scientist)
  - **Effort**: M

- **BL-69** `idea` — **Multi-meter / fleet management**: currently single-meter only. Multiple meters require separate Docker containers with no aggregation view.
  - **Persona**: Priya (IoT Startup Dev)
  - **Effort**: XL

- **BL-70** `idea` — **Auto-train trigger when label count crosses threshold**: the active learning loop is manual at every step. An automatic trigger would close the feedback loop.
  - Configurable threshold (e.g., "train when 50 new labels accumulated")
  - **Persona**: Jordan (Data Scientist)
  - **Effort**: S

- **BL-71** `idea` — **Webhook / Prometheus metrics endpoint**: the only outbound channel is MQTT to Home Assistant. Non-HA users have no observability path beyond polling.
  - `/metrics` endpoint with Prometheus format; optional webhook on reading
  - **Persona**: Priya (IoT Startup Dev)
  - **Effort**: M

- **BL-72** `idea` — **Accessibility improvements (WCAG)**: multiple failures — skip-to-content link, focus-visible styles, accessible ROI canvas, non-color-only confidence indicators. Partly covered 2026-12-25: visible focus on every control, contrast checked by a test, words beside every colour, names for icons and images, coordinates of the regions as fields beside the canvas. Open: a link that skips the navigation, and a check with a real screen reader. From the review, for that check: 12 status lines on the ROI page are hidden while empty, so their first text may not be announced (A11Y-9); the error after a wrong password is not tied to the field, and the setup page names the minimum of 8 characters only after a shorter password was refused (A11Y-14).
  - WCAG 2.4.1, 1.4.1, 4.1.3 compliance
  - **Persona**: Maya (UX)
  - **Effort**: M

- **BL-73** `done` — **Mobile-friendly dashboard**: homeowners checking the meter on their phone is a primary use case. Current dashboard not responsive for small screens. Done 2026-12-25: every page works at a width of 360 px without sideways scrolling, with the navigation as a bar at the bottom.
  - Responsive breakpoints for dashboard, labeling, and training pages
  - **Persona**: Klaus (HA Hobbyist), Linda (Homeowner)
  - **Effort**: L

- **BL-74** `idea` — **Data versioning / soft-delete for prune and mislabel operations**: destructive operations are permanent with no recovery path.
  - Move to trash/archive instead of hard-delete; allow undo
  - **Persona**: Jordan (Data Scientist)
  - **Effort**: M

- **BL-75** `idea` — **Ship a working mosquitto.conf template**: the mosquitto service is in compose but the config file must be created manually with no example provided.
  - Include `mosquitto.conf.example` with sensible defaults
  - **Persona**: Klaus (HA Hobbyist)
  - **Effort**: S

- **BL-76** `idea` — **sin/cos arrow regressor**: training uses MSE on sigmoid, so 9.9↔0.0 is not adjacent; use a 2-output sin/cos head with a circular loss and `training_mode: continuous_sincos`.
  - **Effort**: M

- **BL-77** `done` — **OpenCV arrows: detect the dial centre per crop**: superseded by BL-83. The dial (scale) centre is the wrong target: under the oblique camera the raised needle rotates around a pivot 15-20 px away from it (parallax). `arrows_mode: calibrated` calibrates the needle pivot instead.
  - **Effort**: M

- **BL-83** `done` — **Calibrated arrows mode**: `inference.arrows_mode: calibrated` reads the needle tip around the calibrated pivot and interpolates between the detected scale ticks. Calibration (ticks, pivot via needle-axis intersection plus a radial parallax model for slow dials, offsets via cross-arrow consistency) comes from the raw archive via `POST /api/arrows/calibrate` or `scripts/calibrate_arrows.py`. On 875 debug frames, the cross-arrow MAE went from 0.146 (opencv) to 0.022 held-out.
  - UI: Calib tab (collection session with duration/frame target, auto-calibration, overlay preview, manual pivot) + arrows-mode select on the ROI page — `docs/plans/2026-10-07-calibration-tab-design.md`.
  - Open: recalibration hint on the dashboard when dials fall back to opencv.
  - **Ref**: `docs/plans/2026-10-04-calibrated-arrows.md`, `watermeter/arrow_calibration.py`, `watermeter/calibrated_arrows.py`
  - **Effort**: L

- **BL-84** `idea` — **Calibrated arrows: angle-dependent (harmonic) self-calibration**: after the offset fit, the cross-arrow residual still varies with the needle angle (sinusoidal, up to ~0.06-0.1 at some positions). That is a first-harmonic signature of a small pivot or needle-shape error. Fit offset + cos/sin terms per dial from the consistency residuals, only where the archive covers enough angles. With 2 days of archive (slow dials cover 1-3 of 10 sectors) the held-out gain was marginal (MAE 0.023 -> 0.021, P95 0.075 -> 0.057), so retry with 1-2 weeks of archive.
  - Caveat: the cross-arrow metric cannot see whole-unit errors on the slowest dial; verify it against digit roll-overs or history.
  - **Effort**: M

- **BL-78** `idea` — **Held-out hand-labelled test set for this meter**: digit accuracy figures are on training data; newer arrow labels are biased by OpenCV pre-labelling.
  - **Effort**: M

- **BL-79** `idea` — **Correct DATA_PROVENANCE.md**: most ground truth looks like upstream (jomjol-style) data, not self-collected.
  - **Effort**: S

- **BL-80** `idea` — **Correction engine without previous-value context**: `CorrectionEngine._recalculate_with_replacement` evaluates alternatives via `calculate_total` without `previous_value` (deliberately, so carry context doesn't mask the replacement). A NAN digit that the main path resolved from context then makes every alternative `None`, and signal 1 (rate plausibility) may mis-score. Consider passing context for digit resolution only, or skipping correction when the main total needed carry context.
  - **Ref**: `watermeter/correction.py`, `watermeter/position_utils.py`
  - **Effort**: S

- **BL-81** `idea` — **Informational notes count toward confirmation `min_warnings`**: jitter hold, re-anchor and arrow pair-consistency notes are warnings like any other, so with confirmation enabled every jitter reading can prompt the user. Consider excluding informational notes from the confirmation trigger.
  - **Ref**: `watermeter/confirmation.py` (`should_request`), `watermeter/watermeter_service.py` (`process_reading`)
  - **Effort**: S

- **BL-82** `idea` — **Mark the marker setup as optional in the UI**: with `alignment.method: features` (default for new installs) the AKAZE alignment needs only the reference image and ROIs; the two template markers serve solely as a fallback when feature alignment fails. The ROI setup/config wizard still presents marker selection as a required step. Label it "optional — fallback only" and allow finishing setup without markers.
  - **Ref**: `watermeter/routes/roi.py` (marker endpoints), `watermeter/image_pipeline.py` (`_align`), ROI/config wizard templates
  - **Effort**: S

## P4 — Someday / Maybe

- **BL-42** `idea` — **Git LFS for model files**: binary .xml/.bin/.onnx inflate clone size; relevant if default models are ever shipped in repo
  - **Effort**: M

- **BL-43** `idea` — **Learning rate warmup + early stopping**: pretrained weights receive full LR from epoch 1, risking feature extractor destabilization. No mechanism to stop when validation plateaus. Add warmup schedule + early stopping.
  - Cosine annealing or reduce-on-plateau for scheduler
  - **Persona**: Alex (ML Engineer) — flagged as Should-Fix
  - **Ref**: `training_manager.py:566`
  - **Effort**: S

- **BL-44** `idea` — **Huber loss option for arrow regression**: currently MSE only; Huber more robust to labeling noise
  - **Ref**: `training_manager.py:569`
  - **Effort**: S

- **BL-45** `idea` — **Deduplicate `_create_background_task` helper**: identical code in `app.py:31-39` and `routes/service.py:23-31`
  - **Effort**: S

- **BL-46** `idea` — **Configurable data augmentation**: training transforms hardcoded in `training_core.py:53-80`, users can't adjust intensity via UI
  - **Effort**: M

- **BL-47** `idea` — **Comprehensive API documentation**: README lists only key endpoints; full reference (45+ endpoints) exists only in Swagger `/docs`. Write dedicated API docs or improve endpoint docstrings for auto-generated docs
  - Covers: labeling, config editor, ROI config, training queue, benchmark control, model archive/logs, synthetic data, MQTT config
  - **Effort**: L

- **BL-85** `idea` — **Training notes are lost for successful models**: `config["notes"]` is written only to the metadata of failed trainings, so a note entered for a training never shows up on the finished model
  - **Ref**: `training_manager.py` (`_persist_failure_metadata` vs. the success metadata)
  - **Effort**: S
- **BL-86** `done` — **Config page does not fit a phone**: at 360 px the "Set Value" button stuck out of its card and the description was squeezed into a narrow column. Fixed with the new Config page of `rework-ui-zaehlwerk`.
- **BL-87** `idea` — **Rare crash on stop**: on 2026-12-24 the process ended with a segfault (exit 139) right after SIGTERM, without the shutdown log lines; the other 8 recorded stops were clean and 6 test stops did not reproduce it. No data was lost, and the MQTT Will marks the entities unavailable. The core dump shows the main thread idle in `epoll_pwait2` and the other threads waiting, so the cause is still open. Side effect, fixed 2026-12-24: a crash wrote a 5 GB core dump into the container, which can contain passwords; the entrypoint now disables core dumps. Finding the cause is still to do; it needs a dump from a test container that starts without this limit.
- **BL-88** `done` — **MQTT connection test ignores the login answer**: `/api/mqtt/test` does not wait for the broker's CONNACK, so a wrong password can still be reported as success (found by reading the code, not reproduced). Done 2026-12-25 in `guide-new-installs` (review U2).
- **BL-89** `done` — **MQTT connection test resolves any typed `${VAR}` for any broker**: references are resolved only for the saved broker, and only variables that the saved `mqtt` section already uses.
- **BL-90** `done` — **The config editor could save a file the service cannot load**: the text is now read back the way the service does before it is written, and refused if that fails.
- **BL-91** `idea` — **An aliased secret in the `homeassistant` section reaches the broker**: MQTT discovery publishes some values of that section as they are. Only a hand-edited `config.yaml` can contain such an alias; the web UI refuses to show or save it.
- **BL-92** `idea` — **A cancelled training can end as "failed"**: a job cancelled while it runs does not always get the status "cancelled".
- **BL-93** `done` — **Changes of the trigger settings apply late**: a new `trigger.cyclic_interval` applies only after the current wait, and switching `trigger.mode` from `mqtt` to `cyclic` starts no cyclic readings until the container restarts, although saving says "applied". Restart the cyclic loop on reload. Fits `stabilize-service-runtime`.
  - Done there: the loop is started, stopped or restarted on reload, and the subscription to the trigger topic follows the mode
  - **Ref**: `scheduling.py`, `reload_config` in `watermeter_service.py`, `app.py` (the only caller of `start_cyclic_loop`)
- **BL-94** `idea` — **No INFO messages in `docker logs` without a log file**: with `logging.file: null` the app's INFO messages reach neither a file nor stdout. The lines that do appear in the container log have no time and no level (review F17), although the fault texts send the user there; `logging.format` only affects a log file.
  - **Ref**: `log_file.py`, `watermeter_service.py`
- **BL-95** `idea` — **Some settings still need a restart**: `alignment.marker_confidence_threshold`, `inference.data_collection`, `logging` and `persistence` are read only at the start, although saving says "applied" (found by reading the code).
- **BL-96** `idea` — **Bulk actions on training images delay readings**: the prune preview, its confirmation and the deduplication run on the event loop. Move the work into a thread. The part about the ZIP upload is done since 2026-12-25 (review S-M3): the unpacked size is limited, and the import runs in a thread.
- **BL-97** `idea` — **Interrupted training vanishes after a restart**: if the container runs out of memory during a training, it restarts and readings continue, but the running job and the queue are lost without a message. The Training page should say that the job was interrupted. A training that is killed also leaves a model folder without metadata, which no page lists (review F15). `docker stop` during a training ends with a crash (exit 139, review F16) after the entities were marked offline; BL-87 may have the same cause.
  - **Ref**: `training_manager.py`, `model_manager.py`
- **BL-98** `idea` — **Rate history after a declined reading** (review R13): the first value is stored twice in the rate history, so one copy of a declined first value stays and the next flow is measured against it. Declining after the baseline was moved loses the earlier history. Only installations with `confirmation.enabled` are affected (reproduced for the first value, the rest found by reading the code).
- **BL-99** `idea` — **Benchmark of discrete arrow models with a missing class**: it stops with "Unsupported num_classes" (found by reading the code).
- **BL-100** `idea` — **Crops sent to labelling**: `/api/submit-training` stores every call as a new file, so the same image can be sent twice after a reload of Home, and two calls for one position in the same second overwrite each other (found by reading the code). Refuse identical images and never overwrite. The endpoint also accepts folder names other than `digits` and `arrows`, where no page finds the image again, and does not check that it got an image (review S-m5).
- **BL-101** `idea` — **Cancelled training stored as failed**: a training cancelled during its last seed is recorded as failed, and its `_failed_` entry stays in the model list. The Training page corrects the wording only until a reload.
- **BL-102** `idea` — **Benchmarks after a matrix**: only the last job of a matrix is benchmarked automatically, and "Benchmark all" returns a count of 0 or one too few. Benchmark every job and return the right count.
- **BL-103** `idea` — **Imported images other than .jpg are ignored**: the ZIP upload accepts `.png`, `.bmp` and `.jpeg`, but the statistics and the Explore page read only `.jpg`. Convert them on import or refuse them with a message, and check whether training uses them. The import also does not check whether a file is an image at all (review S-m2).
- **BL-104** `idea` — **Import models from Hugging Face**: the app has only instructions for copying model files. Offer a download in the UI.
- **BL-105** `idea` — **"Name of the meter" has no effect**: the MQTT step saves `homeassistant.device_name`, but the service reads `homeassistant.device.name`. Save the key that is read, and keep a name that was already entered.
- **BL-106** `done` — **"Reload image" stores any answer of the camera**: `/api/roi/fetch-image` does not check that it got an image, so an error page of the camera replaces the reference image. The camera step already checks this. Done 2026-12-25: both store the image through one function, which accepts only a complete image and keeps the old one if storing fails.
- **BL-107** `idea` — **Failed calibration shows raw data**: the message contains a Python dict instead of a sentence per dial.
- **BL-108** `idea` — **Markers are not needed for `alignment.method: features`**: without them the ROI page still opens the Markers step on every visit. Make the step optional for that method.
- **BL-109** `idea` — **A restart ends the alarm of endless rejections** (review R11): the number of rejections in a row is not stored. If the meter value is still refused after a restart, the problem sensor goes off until 10 more readings are refused or the value reaches the age limit (30 minutes, 12 hours with MQTT triggers). Store the count with the state.
  - **Ref**: `meter_state.py`, `persistence.py`
- **BL-110** `idea` — **`/api/status` keeps a declined value** (review R12): after a declined or timed-out confirmation, `total_value` and `last_published_value` still hold the declined value, so a script that reads the API gets a wrong value. Home and Home Assistant are right.
  - **Ref**: `confirmation.py`
- **BL-111** `idea` — **Small scenarios without an automated test** (review R14): a mistake there passes the test suite. "Not read yet" on the ROI page and the default user id of the entrypoint are in no test (removing the code was not noticed). Only scripts started by hand cover the login after a container restart and a killed service in Home Assistant. No test covers running out of memory, a host reboot, an update with own models, use by keyboard and on a phone, and the page side of "Send to labelling". The comparison with the specs (task 2.5) adds: a clean stop as Home Assistant shows it, the comparison on archived images, and that a refresh of Home moves nothing and announces nothing without a change. The scenarios of the three fixes add: the output and exit code of the one-shot mode before and after an update, the restart of the container after a hang, the start of the whole app with damaged statistics files, and an unusable region as Home and Home Assistant show it.
- **BL-112** `idea` — **The raw archive does not say what was read** (review R15): `archive_raw_images` stores only the image. A replay (`scripts/replay_archive.py`) therefore cannot be compared with what the service accepted and sent at that time. Store total, status and published value next to each frame.
  - **Ref**: `_archive_raw_image` in `watermeter_service.py`
- **BL-113** `idea` — **Rare readings refuse normal use**: `max_rate_per_reading` (0.15 m³) does not depend on the time between two readings. Every 15 minutes, a flow above 0.6 m³/h is refused until it ends; once an hour, normal use often is; with one reading a day almost everything is refused, because a larger step needs six agreeing readings. Let the limit grow with the time since the last accepted reading, without accepting misread digits.
  - **Ref**: `plausibility.py`, "Out of Scope" and "Measured effect" of the change `publish-correct-readings`
- **BL-114** `idea` — **Meters without digit regions are never read**: a reading is skipped when `detection.digits.rois` is empty, and the health result then asks for the setup. A meter with dials only therefore works in no image mode, unless separate images are used and digit regions are left in the config. Skip a reading only if there are no regions at all.
  - **Ref**: `_read_once` and `_setup_missing` in `watermeter_service.py`
- **BL-115** `idea` — **The published fault does not say why the camera failed** (review F10): Home, the API and Home Assistant only say "The camera did not deliver an image". Whether it was a 404, no answer or an unknown host is only in the container log.
  - **Ref**: `fetch_whole_image` in `image_pipeline.py`, `_read_once` in `watermeter_service.py`
- **BL-116** `idea` — **Separate images: a missing or broken one is not reported as a camera fault** (review F11): the reading is rejected, the camera is not named, and the problem comes only after 10 rejections. A broken image that was delivered also counts as a new picture, so a camera that otherwise repeats its images is reported later or never (found by reading the code). Treat both as a failed fetch, as for the whole image.
  - **Ref**: `fetch_images` in `image_pipeline.py`, `image_watch.py`
- **BL-117** `idea` — **A shipped model that was copied only in part is never repaired** (review F12): the start sees that the folder is not empty and leaves it. Health reports "no recognition models are loaded" until the folder is deleted by hand. Copy to a temporary name first.
  - **Ref**: `install_model` in `docker-init.sh`
- **BL-118** `idea` — **A long model path can break `config.yaml`** (review F13): a path without quotes and longer than about 120 characters is saved on two lines. If the models folder is empty at the next start, only the first line is replaced, the file is no valid YAML any more and the container does not start. The log names the line.
  - **Ref**: `docker-set-model.py`, `width` in `config_utils.py`
- **BL-119** `idea` — **`health.max_consecutive_rejections: 0` is a permanent problem** (review F19): the value is accepted and reported as "The last 0 readings were rejected". Refuse it, or let 0 switch the check off.
  - **Ref**: `health.py`, `config_check.py`
- **BL-120** `idea` — **A clock that is set back ends the web session** (review F20): a login from the time before counts as issued in the future, so the owner has to log in again.
  - **Ref**: `auth.py`
- **BL-121** `idea` — **A hanging test on the ROI page ends the app only at the next reading**: only the reading loop checks whether the recognition hangs. With `trigger.mode: mqtt` and rare triggers, neither the problem nor the restart comes before the next trigger (found by reading the code).
  - **Ref**: `_restart_if_recognition_hangs` in `watermeter_service.py`, `recognition.py`
- **BL-122** `done` — **`.hashes.json` is written in place**: a full disk or a kill during writing cuts the file off. It then counts as empty, so near-duplicates of the images from before are saved again (found by reading the code). Write it like the files under `/data`. Done 2026-12-27 by `collect-many-images`: the file is no longer used.
- **BL-123** `idea` — **A network drive under `/training` that is gone blocks the readings**: training images are saved after the value was published, but the reading waits for it. If the drive does not answer at all, no further reading starts, and health reports it only after the age limit (found by reading the code).
  - **Ref**: `_read_once` in `watermeter_service.py`, `training_images.py`
- **BL-124** `idea` — **The confirmation for a jump of the rate never triggers**: `confirmation.max_rate_jump_factor` has no effect, because the new value is already applied when the flow since the previous value is calculated, so it is always 0. The check itself works with the state from before (tried both). Pass it the value and the time from before.
  - **Ref**: `should_request` in `confirmation.py`, `_read_once` in `watermeter_service.py`
- **BL-125** `idea` — **Entering regions without a mouse is hard** (review A11Y-1, A11Y-2, A11Y-3): the coordinate fields on the ROI page do not say that they want a share of the image from 0 to 1, and the error for an empty field suggests "12.5", which is then refused. Leaving the first of four empty fields marks the other three as wrong. In the one-column layout, changing the number of digits by keyboard scrolls the focused field out of view.
  - **Ref**: `static/roi-config.js`, `static/number.js`
- **BL-126** `idea` — **Keyboard focus gets lost or is hard to see** (review A11Y-4 to A11Y-7): Tab from the field Architecture on the Training page leads to no visible element. On Home, the focus ring of "Change the camera address" has too little contrast in the fault box, and the link loses the focus at the next refresh. Controls that are disabled during their own action lose it too: Save and "Refresh Home every" on Config, "Send to labelling", "Start collecting".
  - **Ref**: `static/training.js`, `zaehlwerk.css`, `templates/status_fragment.html`, `static/config-editor.js`, `static/dashboard.js`, `static/calibration.js`
- **BL-127** `idea` — **Keys of the Label page** (review A11Y-11, A11Y-12): single keys act wherever the focus is and cannot be switched off, so D deletes an image even with the focus on a menu link; Undo brings it back. The help for the keys is hidden up to a width of 768 px, also on a desktop at 200 % zoom.
  - **Ref**: `static/label.js`, `.label-help` in `static/pages.css`
- **BL-128** `idea` — **Error messages disappear by themselves** (review A11Y-8): after 4 seconds on Config and 6 on Calibration, which is short for slow readers and screen magnifiers. Conflicts, unusable settings and a value that could not be stored already stay. Let every error stay until the next message.
  - **Ref**: `showMessage` in `static/config-editor.js` and `static/calibration.js`
- **BL-129** `idea` — **High contrast mode hides the state of switches** (review A11Y-13): with forced colours a switch is an empty box, on or off, and the bars on the Training page vanish; their numbers stay.
  - **Ref**: `.wm-switch` and `.wm-bars` in `static/zaehlwerk.css`
- **BL-130** `idea` — **Stumbling blocks in the ROI setup** (review U4, U5, U18): the first "Draw" button is already active, so pressing it switches drawing off. On a phone the number of digits is out of sight, and "Every region is drawn" appears after three digits on a meter with five; saving that gives wrong place values. A reload during the setup opens step 1 instead of the first open step, and boxes that were not saved are gone.
  - **Ref**: `static/roi-config.js`
- **BL-131** `idea` — **Unclear texts in the status of Home** (review U8, U10, U16, U19): a camera that is down adds a second entry in internal words. Camera down and value lost together do not mention the loss. "A3 reads 3.0 ... which puts A3 near 3.05" does not tell what is wrong. The headline after 10 rejections and the repeated sentences (U9, U17) are solved in `enter-value-on-home`, except in the message for Home Assistant, which still has internal text. On a phone, two percentages side by side run together.
  - **Ref**: `reading_view.py`, `health.py`, `templates/status_fragment.html`
- **BL-132** `idea` — **The advice of Home leads to a setting that is hard to find** (review U15): `health.max_reading_age_minutes` is only named, and the user has to find it in the YAML text. Offer the limit as a setting. The way to the value (U11) is solved in `enter-value-on-home`.
  - **Ref**: `reading_view.py`, `health.py`, `templates/config_editor.html`
- **BL-133** `idea` — **System messages in the camera and MQTT tests** (review U12): for example "[Errno 111] Connection refused" or "Name or service not known", also for an address that starts with `mqtt://`. Say it in plain words, and remove or name the prefix.
  - **Ref**: `describe_fetch_error` in `url_guard.py`, `routes/mqtt.py`
- **BL-134** `idea` — **Nothing says how many images a training needs** (review U6, U7): neither the README nor the Training page gives a number or a time. Digits that are wrong with high confidence are never collected by themselves. With too few images the training fails with an internal message about sample weights. Check before the start and name the classes that lack images.
  - **Ref**: `templates/training.html`, `training_manager.py`, README
- **BL-135** `idea` — **What to do after a training is not clear** (review U13, U14): "Accuracy" is measured on all labelled images, those of the training included, so it says little about the own meter (see BL-78 for a separate test set). "The last one finished" does not say that the model still has to be activated.
  - **Ref**: `static/training.js`, `templates/training.html`
- **BL-136** `idea` — **Some settings are ignored without a clear message** (review UP-m1, UP-m4, UP-m5): a refresh interval above 60 s from an older config falls back to 5 s, and the Config page does not name the limit. A wrong `trigger.mode` or `inference.arrows_mode` is accepted without a note. With the same key twice the service runs, but the editor shows only line and column and not the text, so it cannot be corrected there.
  - **Ref**: `config_check.py`, `refresh_interval` in `config_utils.py`, `get_config` in `routes/config.py`
- **BL-137** `idea` — **A new install without a broker never reads by itself** (review UP-m7): `trigger.mode` is `mqtt` in the shipped config. Since `enter-value-on-home` the setup offers to skip MQTT, which switches to a fixed interval; whoever leaves the setup before that step still gets no reading. The health result says "The reading is current" although there was no reading yet, for up to 12 hours.
  - **Ref**: `config.yaml`, `health.py`, the MQTT step in `static/roi-config.js`
- **BL-138** `idea` — **Gaps in the installation documents** (review UP-m6, UP-m8, UP-m9, UP-m11, UP-m12, UP-m13):
  - `.env.example`: names the page `/config` instead of `/config-editor`, does not say that the MQTT variables work only after their lines in the compose file are uncommented, calls `RENDER_GROUP` documentation only although the GPU file uses it, and lacks `PUID` and `PGID`.
  - `LOG_LEVEL` is documented, but no code reads it.
  - Quick Start: does not mention `PUID` and `PGID`, so a host user with an id other than 1000 cannot edit the files.
  - No section on updating, and the box at the top of the README says there is nothing to do although later sections name steps.
  - `DOCKER.md` uses the container name `watermeter` in the troubleshooting; the compose file calls it `watermeter-dashboard`.
  - Memory and disk are slightly higher than stated (565 MiB and 4.15 GB measured), and an update needs room for both images.
- **BL-139** `idea` — **`PUID` and `PGID` that cannot be used are ignored silently** (review UP-m10): the log says "Remapping" for 0, for an id that exists in the image and for text. With an existing group, the files get another group than the app runs with. Readings work in all cases.
  - **Ref**: `docker-entrypoint.sh`
- **BL-140** `idea` — **The architecture of a training is not checked before it becomes a folder name** (review S-m1): with an unusual name, the log of a failed training can end up in a new folder outside the models folder. Only a logged-in user can start a training.
  - **Ref**: `routes/training.py`, `training_manager.py`, `_validate_model_id` in `model_manager.py`
- **BL-141** `idea` — **The image contains outdated Ubuntu packages** (review S-m8): the scan of the base image lists 4 high findings with a fix. By their descriptions they need local access in the container, and the app runs there without special rights. Install the package updates during the build.
  - **Ref**: `Dockerfile`
- **BL-142** `idea` — **A ZIP import that is interrupted leaves files behind** (review F22): after a kill while the images are stored, a part of them is in the class folders (894 of 20,000 in one test) and nothing says so. Importing the ZIP again adds these a second time with `_imported` in the name. The unpacked copies stay in `/tmp` of the container, about 160 MB per kill in the test, and survive a restart; they go only when the container is recreated. Delete them at the start, and name an interrupted import on the Training page.
  - **Ref**: `training_import.py`, `routes/training.py`
- **BL-143** `idea` — **The image size of a model is not checked against the configuration**: most exports accept any size, so a wrong `inference.digits_resolution` or `arrows_resolution` only makes the readings worse. It is set when a model is activated, so this needs an edit by hand or an older version that activated a model with a damaged `metadata.json`. In the same way, a model without `metadata.json` that has the right number of outputs but other classes is not noticed.
  - **Ref**: `model_outputs.py`, `validate_model_config` in `inference.py`
- **BL-144** `idea` — **A benchmark trusts the metadata of the model**: if `metadata.json` is damaged or missing, a regression dial model is tested as a classifier and gets a wrong accuracy. No reading is affected. The page offers no benchmark for a damaged file, but the API does. Use `model_outputs.py` there too.
  - **Ref**: `_execute_benchmark` in `training_manager.py`
- **BL-145** `idea` — **A calibration is not refused if the needles were not found**: with needles that are not red, it runs on red print and can end as "Calibrated" (seen in a test with blackened needles). The pages warn before, but nothing stops it. Refuse a dial if most images hardly show the needle colour.
  - **Ref**: `calibrate_dials` in `arrow_calibration.py`, `lacks_needle` in `calibrated_arrows.py`
- **BL-146** `idea` — **Repeated camera images count for the calibration target**: with a reading every minute and a picture every 5 minutes, a target of 20 images is reached with 4 different ones. The default of 24 hours is not affected much.
  - **Ref**: `on_frame` in `calibration_session.py`
- **BL-147** `idea` — **Home does not count incomplete readings that are rejected**: if every reading is refused because a digit is not clear, the status says "The last reading was rejected" also after several of them. Only complete readings that are rejected are counted there. Name the number in both cases.
  - **Ref**: `_rejected` in `reading_view.py`
- **BL-148** `done` — **The collection of training images drops different dial positions as duplicates**: the check compares with every waiting image, also of other dials and positions. In a test with images of one meter it kept 22 of 1168 images and 22 of 91 positions. Compare only images of the same dial at the same position. The clean-up at the start has the same fault. Images that were deleted or labelled otherwise still count towards the limit per class. Done 2026-12-27 by `collect-many-images`: a new filter for all places, no limit per class, no clean-up at the start.
  - **Ref**: `data_collector.py`, `image_filter.py`
- **BL-149** `done` — **Dial labels are cut off, not rounded**: a reading of 3.47 is collected as 3.4, so labels are 0.05 too low on average, and a regression model learns that. Round for regression; check what discrete models with floored classes need before changing it. Done 2026-12-27 by `collect-many-images`: the class stays cut off for discrete models, the file name keeps the exact reading for regression.
  - **Ref**: `labelled_dial_value` in `image_filter.py`
- **BL-150** `planned` — **Dial images labelled by the calibration**: with calibrated dials, the raw archive (`alignment.archive_raw_images`) becomes labelled training images without work by hand. Decided: these images go into the training without anybody looking at them, and the raw archive is the source. A change of its own, after `collect-many-images`.
  - **Start**: a button on the Training page, active with calibrated dials, runs in the background like the calibration job. 875 images took about 3 minutes with 6 processes, including the digits, which are not needed.
  - **Mark**: `_by=calibration` in the file name, so that these images can be counted and removed together.
  - **Left out**: dials without a fitting calibration, too little needle colour, low confidence, and dials that contradict the next faster one by more than 0.1 (in a test 0.8 %, 2.5 % and 0.5 % of the readings of three dials). The fastest dial has no such check.
  - **Thinning**: `image_filter.py`; it kept 132 of 3500 dial images.
  - **Ref**: `scripts/replay_archive.py`, `alignment.archive_raw_images`

- **BL-151** `idea` — **MobileNetV4 does not learn to read dials**: with our training settings `mobilenetv4_conv_small` read dials far worse than other architectures, and `mobilenetv4_conv_medium` learned nothing from the first epoch on. Digits were not tried. Find the cause (learning rate, normalisation, precision), then decide about suggesting them again.

- **BL-155** `idea` — **Use the last value when a dial stands between two digits**: if a dial contradicts the next faster one by 0.35 or more, two digits are possible, and `calculate_total` could take the one closer to the last value. Simulated with a calibration that is off by up to 0.54: accepted wrong values fall from 22.7 % to 0 % at 0.5 litres per reading, from 8.8 % to 0 % at 10 litres, and from 15.7 % to 7.1 % with 0.09 m³ used during a gap of 3 hours.
  - **Why not now**: it only acts while a calibration is badly off, which `calibrate-slow-dials` prevents and reports. After a gap it guesses, a wrong last value could hold itself, and it needs rules for gaps like those for the whole number.
  - **Ref**: `openspec/changes/calibrate-slow-dials/design.md` (D6)
