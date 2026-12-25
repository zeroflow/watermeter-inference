# Design

## Context

See proposal.md for motivation. The plan builds on the result of `publish-correct-readings` (called "the value change" below), not on today's code. All outputs take their result from `health.evaluate()`, a pure function that runs once a minute and after every reading. A new problem therefore needs one field in the snapshot and one reason, and then appears on Home, in the API and in Home Assistant.

## Goals / Non-Goals

**Goals:** every fault of F2 to F9 is visible or harmless; few rules; no new settings.

**Non-Goals:** repairing causes outside the app (camera, disk, driver); an outside watchdog.

## Decisions

### D1: Configured alignment fails closed (F2)
In `ImagePipeline._align` the last fallback "nothing to align against" stays only for a config that asks for no alignment.

| Configured | Reference image | Two or more markers | Result |
|---|---|---|---|
| `features` | usable | any | features, then markers, as today |
| `features` | missing or unusable | yes | markers, as today |
| `features` | missing or unusable | no | **fails: `reference_missing` or `reference_unusable`** |
| `template` or no method | any | yes | markers, as today |
| `template` or no method | any | no | no alignment, as today |

`health.py` gets a text and a hint for each alignment reason instead of the bare code. For a missing reference: "Take a new reference image on the ROI page, then check that all regions still fit." The second half matters: the regions were drawn on the lost image, and the app cannot know whether the camera has moved since. An owner who wants no alignment sets `alignment.method: template` without markers; the hint says so.

The value change depends on this: crops from the wrong place can show clear but wrong digits three times in a row.

- **Fresh install:** the shipped config says `features`, but without digit regions no reading starts, and Home leads to the setup, which stores the reference first.
- **One marker** with `template`: no alignment, as today. The ROI page always saves two.
- **One-shot mode:** same rule. It ends with exit code 1 and the message if its config says `features` and there is no reference. The shipped test config has no method.
- **Error attribute in Home Assistant:** `last_error` of the pipeline status keeps the reason code; only the message and the hint are new texts.
- **Recorded outputs:** the test that compares every output with an old recording runs without the new alignment texts, so it still shows that nothing else changed.
- **Damaged reference:** `cv2.imread` accepts a JPEG that is cut off and fills the rest with grey; half of the test image still gave 414 of 611 keypoints. The reference is therefore read with `imdecode`, which refused all cut images in the test, as for camera images.
- **Storing:** both routes store a new reference through one function: decode, write a temporary file, replace. This closes BL-106.

| Alternative | Why not |
|---|---|
| Go on and report a problem | The wrong value is still published |
| Fail closed only if a reference existed before | Needs a stored marker, which is lost together with `/data` |
| Fetch a new reference automatically | The regions could be off without notice: exactly the fault to prevent |

**Who is affected by the update:** installs with `features`, no usable reference and no markers. That needs a hand-written setup or a lost `/data`. "Too little detail" is rare: the test image still had 126 keypoints after heavy blurring, 30 are needed.

### D2: Same image for longer than the age limit (F3)
A new module `image_watch.py` knows whether an image is a repeat. The service gives it the fetched bytes; it returns an image id (a hash) and keeps the time at which these bytes arrived first. If the latest fetch still brings the same bytes, and the time between first and latest is above `max_reading_age_s`, the reason is `image_repeated`. It ranks below a failed pipeline and above rejections, because it is their cause.

- The limit is the existing one: three reading intervals but at least 30 minutes, 12 hours with `mqtt`, or `health.max_reading_age_minutes`.
- The time counts between fetches, not until now. If the readings stop, the age check reports that.
- A failed fetch changes nothing, nor does an answer that is no complete image. With separate images, the hash covers all of them. If one is missing, the fetch has failed: the reading is judged as before this change, and the time goes on.
- The time is kept in memory. After a restart a dead camera is noticed one limit later.
- Readings with the same image are still accepted and published, and "Last Good Reading" goes on. Within the limit this is normal operation.

**Evidence:** 875 archived pictures of a live camera, one per minute, were all different. AI-on-the-edge by default takes one every 5 minutes, so up to 6 readings with the same bytes are normal at one reading per minute.

**False alarm:** a camera that takes pictures less often than every 30 minutes, read more often. The message names `health.max_reading_age_minutes`. This is an honest result: the value really is that old.

| Alternative | Why not |
|---|---|
| Count repeats (for example 10) | At one reading per minute an alarm after 10 minutes, at one per hour after 10 hours |
| Learn the interval of the camera | More state; a camera that dies early teaches nothing |
| Fixed limit of 12 hours | No false alarm, but half a day of a frozen value |
| `Date` or `Last-Modified` header, EXIF | Not checked which cameras send them, and they can be wrong |
| Compare the content instead of bytes | A meter at rest looks the same all night |
| Do not accept a repeated image | Rejections every minute with a normal AI-on-the-edge camera |

**What a repeat does to the acceptance.** The value change accepts a doubtful step, a first value or a moved baseline after several agreeing readings. One picture read three times would fake that. The service passes the image id to `PlausibilityChecker.evaluate`. There are three runs: the doubtful steps, which also cover the first value, and the moves of the baseline up and down. Each run remembers the id of its last reading, and a further one with the same id takes its place: with the same result it neither extends nor ends the run. Everything else is judged as usual, so a changed setting or region takes effect on the same picture. For a repeat, two more things stay as they are:

- **The rejection counter.** Otherwise a camera with a picture every 5 minutes, read every minute, would report "rejected repeatedly" while the first value still waits for its third picture.
- **The time from which the flow is calculated, and the rate history.** Otherwise the water of 5 minutes would count for one minute, and normal use would become a doubtful step. The time ends with the first arrival of the picture that is judged: otherwise a picture that was too fast would count as slow enough some minutes later. Only a picture from before the last value, or the one it was read from, gives the time until now. The whole number, the correction and the confirmation use the same time.

A repeat adds nothing to the rate history, so declining it in the confirmation removes nothing from there.

Ids instead of a flag "is new": after a reset or a manual value the runs are empty, so the same picture counts once. After a restart too. Without an id every reading counts, for callers that have no image.

A camera that is dead from the start is reported by `image_repeated` or the age limit, not by the number of rejections.

**Test setups with one fixed image** use a stub that behaves like a live camera: nginx appends its request id behind the end of the JPEG (`add_after_body`, part of `nginx:alpine`). Tested: three requests, three different hashes, identical pixels. No exception in the app, and no long age limit. The test image itself cannot give a first value: one digit is not clear, and the last one is turning. The scripts enter it by hand; the first value was verified with an invented meter at rest, made from the test image (task 3.3).

| Setup | Effect |
|---|---|
| `debug_clean.sh`, `scripts/health_check.py` | the new stub config (`tests/fixtures/camera_stub.conf`) |
| `reading_scenarios.py` and other fake cameras in unit tests | add a counter to the bytes, unless the repeat is the subject |
| One-shot mode (`oneshot_test.sh`, `test_oneshot.py`) | nothing: it has no previous value and does not use the acceptance |
| CI smoke test, other integration tests | nothing: no regions or no camera |
| `dashboard_health_check.py` | nothing: it enters the value by hand, reads the picture that is shown then, and ends long before the limit |

Alternatives: accept a repeated image if it is the only one ever seen (a frozen camera would set the first value); a setting for tests (would end up in real configs); set the value by hand in every script (hides the normal start).

### D3: Age from the monotonic clock (F8)
The service notes `time.monotonic()` at its start, at a reset, with every accepted value and with every image. Snapshot fields become ages in seconds instead of times. The wall clock is used only if the last value is from before the start. A declined confirmation puts the noted time of the value before back, so its age stays known. A stored time in the future still counts as unknown, and the age then counts from the start. The same applies as long as a stored value seems to be younger than the service: it was accepted before the start, so one of the times is wrong. Otherwise the problem would end when the clock reaches the stored time. One minute of difference is allowed, for small corrections of the clock.

"Last Good Reading" stays the stored time. If it lies in the future after a correction of the clock, it is shown as now minus the known age. While a host sleeps the monotonic clock stands still; the app does not read then either.

**One answer for all.** The question "how long ago was the last accepted value" is answered in one module, `elapsed.py`, with the answer unknown for a missing or wrong time. It has two functions, because they differ with a slow camera: the age of the reading (health and `last_valid_reading_age_seconds`), and the time in which the water has flowed, from picture to picture (whole number, plausibility check, confirmation, correction). The time from which a waiting step counts in the health result is monotonic too. What unknown means stays with the user: health counts from the start, the value change counts it as one day, everywhere it judges a value. This also solves F18: after the clock was set back, catching up was blocked. The times in the rate history stay wall clock times, because they are stored.

Alternative: notice clock jumps and correct all times. More code, and it has to tell a jump from a long pause.

### D4: A value that is not stored (F4)
`StateStore` keeps the content it wants on disk and the last error. `save` and `clear` first update that content, then write. After an error the store counts as not stored, and later calls build on the content in memory, not on the old file. Every reading that ends, accepted or not, tries again. A value that waits for a confirmation is not part of it, because it was never given to the store. `published_value` and `last_reset` of the value change are part of the content, so a cycle announced on a full disk is stored with the next successful try. If the service restarts before that, the cycle is announced again; the problem is on all that time.

Health reason `value_not_stored`, below all others: "The meter value cannot be stored (No space left on device), so a restart brings back an older one or none." It also covers a reset and a start without a value, so it does not call the reading current. It is on at once, without a grace period. A directory that cannot be created is handled the same way at the start instead of ending it.

- **Nothing to store, nothing to write.** As long as no value was accepted, set or reset, a try only creates the directory and writes a temporary file of 4 KB there. It never writes or deletes `state.json`: a disk that is mounted late can bring a good one.
- **At the start** the directory is tried in the same way. Otherwise a restart on a full disk would show the older value with the problem off until the next accepted reading, which is the case the review found.
- **With a lost value** (`value_lost` of the value change): a value that counts ends the loss in memory, also if it cannot be stored. The reason is then `value_not_stored`, because the lost value matters no more, only the missing storage. The damaged copy stays until a value is really stored. After a restart before that, `value_lost` is on again, which is true: the new value is gone too.
- **Deleting the damaged copy** is part of storing. If it fails, the value counts as not stored and it is tried again; otherwise a later reset could leave the copy alone and report a loss.
- **Log:** once when it begins or the cause changes, and once when it ends.

Setting the value: it is applied and published, but the answer is 500 with `success: false`, `applied: true` and the cause. The Config page already shows the message of a failed answer. Reset behaves the same. A reset over MQTT has no answer; the health result shows it.

| Alternative | Why not |
|---|---|
| Refuse the manual value and change nothing | The owner corrects a wrong value; keeping it wrong helps nobody |
| Answer "success" with a warning | A script would not notice |
| Problem only after several failures | The fault is certain at once, and only a restart shows the damage |

### D5: Damaged statistics (F6)
The value change puts a damaged `state.json` aside. Its renaming becomes one helper that reads a JSON file and checks its structure. On damage it renames the file to `<name>.damaged`, replacing an older copy, logs a warning and returns nothing. `metrics.json`, `failure_history.json` and `collection_counts.json` use it. A file that cannot be read because of permissions is not damaged: it is not renamed, and the statistics start empty. The next save replaces it, as before. If only one section has a wrong type, the file counts as damaged as a whole. Single events of the metrics with an unusable time are dropped, as before.

The helper is a module of its own, `json_files.py`. It also writes: the value change left three copies of "temporary file, then replace", and `collection_counts.json` was written in place, so a full disk cut it off. Writing creates the directory if it is missing, so metrics and failure history no longer end the start without one.

For `state.json` nothing changes: there the copy is also the marker for `value_lost`. Alternative: repair section by section; more code for numbers that nobody needs for the reading.

### D6: Which settings are usable (F5)
A new module `config_check.py` has one function: it takes the loaded config and returns a usable one and the list of unusable settings. `load_runtime_config` uses it for start and reload, the editor for its answer. Rules:

1. **Missing or empty is the default.** That covers whole sections. Where the code has a default today, that one stays; where it has none, the value of the shipped `config.yaml` counts.
2. **Usable is what the code can work with,** judged by the type in `CONFIG_SCHEMA`: numbers, lists and sections. A number written as text counts as a number, and the log level may be in any case. Limits, unknown keys, choices, switches and numbers in text fields are not judged, because such values work today, for example `cyclic_interval: 5` or `device: GPU.0`. A few numbers need a lower limit because the code fails below it; the test of task 2.1 finds them.
3. **Unusable:** the editor refuses it with name and expected type. At the start and at a reload it counts as missing and is named in the log and on the Config page. Values are never quoted, because of secrets.
   **Exception: where the digits are.** An unusable value in `detection`, an unusable `alignment` section, or unusable image names with separate images have no safe default: without its dials a meter would still give a value, but a wrong one. All regions then count as missing, so no reading starts and the existing problem "Setup is not finished" is on. Markers are only judged without `method: features`, which does not need them.
4. **Only the editor refuses.** Other pages change single, checked settings and must work with an old bad value elsewhere in the file.

**Empty with a meaning.** Some empty values work today and keep their meaning instead of the default: a switch is off, a trigger, reset or response topic is none, `images.timeout` is no limit. The default of `homeassistant.device.name` is "Water meter", which Home shows today without a name, not the shipped one. A missing `count` of regions stays as it is; an empty one means all regions.

The two places that work on the file itself, the editor and the comments, keep seeing the original. The check never writes.

**Evidence:** a prototype set every known setting to six bad values. 14 settings stopped the start, 7 more the health result, 4 more Home. That run becomes the test (task 2.1). With readings, broker and more values it found 88 settings. None of the 45 configs checked has an unusable value; the full schema would have refused four of them for unknown keys.

- **Log file:** if it cannot be opened, the service logs to the container log and says so there, without the configured path. Done in group 4, in `log_file.py`.
- **Not valid YAML, not UTF-8, not readable or empty:** the service cannot start; the editor never writes such a file. An empty file is damage, not a wish for all defaults, which would switch Home Assistant off. It ends with one message: file, line, column, "correct the file on the host and restart". No traceback.

| Alternative | Why not |
|---|---|
| Save only what passes the full schema | Refuses configs that work today, and does not find a missing section |
| Try to build the service before saving | Has side effects (files, log handlers), and does not find text that fails later |
| Start with the whole default config | Reads with other settings than the owner wrote, without regions |
| Start the web UI without readings | A second operating mode for a rare case that needs access to the host anyway |

### D7: Training images (F7)
Low-confidence images and the data collection are saved after the value has been accepted or rejected and published, in a worker thread. A new module `training_images.py` does both and catches every error. It is logged once, and once more when saving works again. Images are written to a temporary name first, with the helper image of the next dial before the image itself. The button on Home that keeps an image uses the same function.

- **When saving works again:** a directory that failed is tried with a small temporary file after each reading that saves nothing there, as for the state file (D4). Digits and dials can be separate mounts, so each directory counts on its own.
- **Collection directory:** it is created with the first image, no longer at the start. So a missing one cannot end the start, and the collection goes on once the directory can be created.
- **Counters of the collection** are statistics in the data directory. If they cannot be written, the images are still saved and the count goes on in memory. That is logged once, and is not shown on the Label page: the data directory has its own problem (D4).
- **Removing duplicates at the start** cannot end the start either.

The failure is no health problem and no warning of the reading: warnings can trigger a confirmation, and the value is right. The Label page shows one line, "Images are not saved: No space left on device". Alternative: check the free space before; does not cover read-only or permissions.

### D8: Recognition with a limit (F9)
A new module `recognition.py` hands all crops of a reading to one thread. The lock of the models notes when it was taken for the current position. The reading looks once a second; if one position takes more than 120 s, the recognition counts as hanging. It does not matter who started that position: a test on the ROI page that hangs blocks the readings in the same way.

It is a daemon thread and not one of the shared worker threads: those are waited for when the process ends, so a hanging one would block every normal stop.

**Cost:** measured with 7 crops on 4 CPU cores, before and after by turns, 5 and 2 runs, load of the other processes about 2 of 16 cores. Shipped models: 17.2 ms before, 17.9 ms after (median of 200 readings each). A larger digit model with calibrated dials: 33.6 and 33.9 ms. The predictions of 40 archived frames were identical in all three dial modes with the correction on and off, and so were the results of 120 readings per mode. The event loop was late by the whole recognition before (18 to 35 ms) and by 1.2 ms at most now, so pages answer during a recognition. The limit is more than a thousand times the normal duration and counts per position, so slow hosts, a running training and waiting for a model reload do not trigger it. It is a constant.

**Then:**

1. The reading fails with "The recognition has not answered for 2 minutes". Health is published, so Home Assistant has the reason.
2. If a recognition has worked since the start, the process publishes "offline" and ends with `os._exit(1)`. A normal exit would wait for the hanging thread; tested: it never ends. "Worked" means that all positions of a reading were finished and at least one was recognized. A single position is not enough: a driver that hangs only with the dial model would otherwise restart the container forever.
3. If none has worked, it stays up with the problem on. Otherwise a broken driver would restart the container every few minutes, and the start-up grace period would show "no problem" each time.

While it stays up, readings fail at once without a new thread. If the call returns after all, readings go on.

Whatever else needs the recognition (test on the ROI page, model reload) gives up when the position in front of it takes more than 5 s, with the same message. It does not count the whole wait, because on a slow host a reading can take longer than that. A model reload is not a position: readings wait for it without a limit. The two test routes also move off the event loop and have the limit of 120 s themselves. In `reload_config` the models come last, so that a failed reload leaves no other setting behind; the answer says that the change is saved and is used after a restart.

Because the event loop goes on, a change of the configuration or the models can now arrive between two positions. A reading therefore uses the configuration from its beginning for all positions. Each prediction carries what the total needs to know about its model, as before.

**What cannot be recovered:**

- Without a restart policy the container stays stopped after step 2. Home Assistant shows the entities as unavailable. The compose file, `debug.sh` and the example in `DOCKER.md` set a policy.
- A driver that hangs again after the restart needs the owner, often a restart of the host.
- A hang that blocks the whole interpreter, or one while a model is loaded, stops the web UI as today. The problem sensor expires after 5 minutes and Docker says `unhealthy`; nothing restarts it.
- A hang in the image alignment or on a dead network drive ends the readings; the age check reports it after its limit.
- A training that runs at that moment is lost.

| Alternative | Why not |
|---|---|
| Only report, never end | Nothing recovers without the owner |
| Recognition in its own process that can be killed | Full recovery, but models in a second process, a new failure path and more memory on small hosts, for a fault nobody has seen |
| Let `/health` fail | Docker does not restart an unhealthy container |
| Always end | Restart loop, see step 3 |

### D9: Order with `publish-correct-readings`
The value change is implemented first. Groups 3 to 5 of the tasks start after it is on `main`, because they change `plausibility.py`, `persistence.py` or `watermeter_service.py`. Groups 1 and 2 touch none of them and can be done earlier, also at the same time. The one shared file is then `health.py`: group 1 only adds texts for alignment reasons.

| Place | Result of the value change | Added here |
|---|---|---|
| `evaluate` | runs of agreeing readings, a wait for a doubtful step and a first value | image id; a repeat does not count; seconds instead of the time of the last value |
| time since the last value | from the clock, unknown is one day | one module, monotonic |
| `waiting_since` | when a step began to wait, from the clock | monotonic |
| `StateStore` | `last_reset`, damaged file, what a reset keeps | content in memory, error, retry |
| Manual value, reset | what is published | answer on a storage error |
| `_read_once` | accept and publish steps | image id, order of saving images, worker thread |
| `inference.py` | read digit, shifted copies: 16 more runs per reading | time of the current position, limited wait for the lock |

Until group 3 is done, a repeated image counts as agreement. No release should be tagged between the two changes.

Order of the reasons: setup, camera address, failed pipeline, `value_lost`, `image_repeated`, rejections, age, `value_not_stored`.

## Risks / Trade-offs

- [Readings stop after the update where the reference is missing] → Intended; problem with the repair, upgrade note.
- [False alarm with cameras that take rare pictures] → The message names the setting; upgrade note.
- [A new reference image after a loss does not fit the old regions] → The hint asks to check them. The app cannot detect it.
- [With a slow camera the first value or a correction takes as many pictures as configured, not readings] → Intended: 3 pictures at 5 minutes are 10 to 15 minutes. The status says that the value waits.
- [A default replaces an unusable limit without the owner noticing] → Named in the log and on the Config page; until now the service did not work at all with such a value.
- [Ending the process during a false alarm] → 120 s per position against 10 ms; only once per start.
- [Code that relied on recognition blocking everything] → The processing lock still allows one reading at a time; model reloads hold the recognition lock.

## Migration Plan

No manual steps. An older version reads all files unchanged and ignores `*.damaged`. After a rollback the old behaviour is back.
