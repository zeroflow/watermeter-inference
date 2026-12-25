# Design

## Context

See proposal.md for motivation. All outputs take their result from `health.evaluate()`, a pure function that runs once a minute and after every reading. A new problem therefore needs one field in the snapshot and one reason, and then appears on Home, in the API and in Home Assistant.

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

- **Fresh install:** the shipped config says `features`, but without digit regions no reading starts, and Home leads to the setup, which stores the reference first.
- **One marker** with `template`: no alignment, as today. The ROI page always saves two.
- **One-shot mode:** same rule. It ends with exit code 1 and the message if its config says `features` and there is no reference. The shipped test config has no method.
- **Damaged reference:** `cv2.imread` accepts a JPEG that is cut off and fills the rest with grey; half of the test image still gave 414 of 611 keypoints. The reference is therefore read with `imdecode`, which refused all cut images in the test, as for camera images.
- **Storing:** both routes store a new reference through one function: decode, write a temporary file, replace. This closes BL-106.

| Alternative | Why not |
|---|---|
| Go on and report a problem | The wrong value is still published |
| Fail closed only if a reference existed before | Needs a stored marker, which is lost together with `/data` |
| Fetch a new reference automatically | The regions could be off without notice: exactly the fault to prevent |

**Who is affected by the update:** installs with `features`, no usable reference and no markers. That needs a hand-written setup or a lost `/data`. "Too little detail" is rare: the test image still had 126 keypoints after heavy blurring, 30 are needed.

### D2: Same image for longer than the age limit (F3)
The service keeps a hash of the last image data and the time at which these bytes arrived first. If the latest fetch still brings the same bytes, and the time between first and latest is above `max_reading_age_s`, the reason is `image_repeated`. It ranks below a failed pipeline and above rejections, because it is their cause.

- The limit is the existing one: three reading intervals but at least 30 minutes, 12 hours with `mqtt`, or `health.max_reading_age_minutes`.
- The time counts between fetches, not until now. If the readings stop, the age check reports that.
- A failed fetch changes nothing. With separate images, the hash covers all of them.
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

`debug_clean.sh` serves one fixed image and gets a long `max_reading_age_minutes`. The one-shot test, the integration tests and the scripts end before the limit or have no camera.

### D3: Age from the monotonic clock (F8)
The service notes `time.monotonic()` at its start, at a reset, with every accepted value and with every image. Snapshot fields become ages in seconds instead of times. The wall clock is used only if the last value is from before the start, or was put back by a declined confirmation. A stored time in the future still counts as unknown, and the age then counts from the start.

"Last Good Reading" stays the stored time. If it lies in the future after a correction of the clock, it is shown as now minus the known age. While a host sleeps the monotonic clock stands still; the app does not read then either.

Alternative: notice clock jumps and correct all times. More code, and it has to tell a jump from a long pause. The plausibility check also uses the wall clock (F18); that is part of how a value is accepted and goes to the backlog.

### D4: A value that is not stored (F4)
`StateStore` keeps the content it wants on disk and the last error. `save` and `clear` first update that content, then write. After an error the store counts as not stored, and later calls build on the content in memory, not on the old file. Every reading that ends, accepted or not, tries again. A value that waits for a confirmation is not part of it, because it was never given to the store.

Health reason `value_not_stored`, below all others: "The reading is current, but it cannot be stored: No space left on device. After a restart an older value comes back." A failing directory at the start is handled the same way instead of ending the start.

Setting the value: it is applied and published, but the answer is 500 with `success: false`, `applied: true` and the cause. The Config page already shows the message of a failed answer. Reset behaves the same. A reset over MQTT has no answer; the health result shows it.

| Alternative | Why not |
|---|---|
| Refuse the manual value and change nothing | The owner corrects a wrong value; keeping it wrong helps nobody |
| Answer "success" with a warning | A script would not notice |
| Problem only after several failures | The fault is certain at once, and only a restart shows the damage |

### D5: Damaged statistics (F6)
One helper reads a JSON file and checks its structure. On damage it renames the file to `<name>.damaged`, replacing an older copy, logs a warning and returns nothing. `metrics.json`, `failure_history.json` and `collection_counts.json` use it. A file that cannot be read because of permissions is not damaged: it stays, and the statistics start empty. If only one section has a wrong type, the file counts as damaged as a whole.

The parallel change does the same for `state.json` and should use this helper. Alternative: repair section by section; more code for numbers that nobody needs for the reading.

### D6: Which settings are usable (F5)
A new module `config_check.py` has one function: it takes the loaded config and returns a usable one and the list of unusable settings. `load_runtime_config` uses it for start and reload, the editor for its answer. Rules:

1. **Missing or empty is the default.** That covers whole sections. Where the code has a default today, that one stays; where it has none, the value of the shipped `config.yaml` counts.
2. **Usable is what the code can work with,** judged by the type in `CONFIG_SCHEMA`: numbers, lists and sections. A number written as text counts as a number, and the log level may be in any case. Limits, unknown keys, choices, switches and numbers in text fields are not judged, because such values work today, for example `cyclic_interval: 5` or `device: GPU.0`. A few numbers need a lower limit because the code fails below it; the test of task 4.1 finds them.
3. **Unusable:** the editor refuses it with name and expected type. At the start and at a reload it counts as missing and is named in the log and on the Config page. Values are never quoted, because of secrets.
4. **Only the editor refuses.** Other pages change single, checked settings and must work with an old bad value elsewhere in the file.

The two places that work on the file itself, the editor and the comments, keep seeing the original. The check never writes.

**Evidence:** a prototype set every known setting to six bad values. 14 settings stopped the start, 7 more the health result, 4 more Home. That run becomes the test. None of the 45 configs checked has an unusable value; the full schema would have refused four of them for unknown keys.

- **Log file:** if it cannot be opened, the service logs to the container log and says so.
- **Not valid YAML:** the service cannot start; the editor never writes such a file. It ends with one message: file, line, column, "correct the file on the host and restart". No traceback.

| Alternative | Why not |
|---|---|
| Save only what passes the full schema | Refuses configs that work today, and does not find a missing section |
| Try to build the service before saving | Has side effects (files, log handlers), and does not find text that fails later |
| Start with the whole default config | Reads with other settings than the owner wrote, without regions |
| Start the web UI without readings | A second operating mode for a rare case that needs access to the host anyway |

### D7: Training images (F7)
Low-confidence images and the data collection are saved after the value has been accepted or rejected and published, in a worker thread. An error is caught there. It is logged once, and once more when saving works again. The images are written to a temporary name first. The collection directory that cannot be created at the start only switches the collection off.

The failure is no health problem and no warning of the reading: warnings can trigger a confirmation, and the value is right. The Label page shows one line, "Images are not saved: No space left on device". Alternative: check the free space before; does not cover read-only or permissions.

### D8: Recognition with a limit (F9)
`run_inference` hands all crops of a reading to one worker thread. `InferenceService` notes when it began the current position. The reading looks once a second; if one position takes more than 120 s, the recognition counts as hanging.

**Cost:** measured on 4 CPU cores with 7 crops. Shipped models: 17.4 ms on the event loop, 18.3 ms in a thread. Large models: 71.9 and 72.3 ms. The event loop was late by 1 ms at most, so pages now answer during a recognition. The limit is more than a thousand times the normal duration and counts per position, so slow hosts, a running training and waiting for a model reload do not trigger it. It is a constant.

**Then:**

1. The reading fails with "The recognition has not answered for 2 minutes". Health is published, so Home Assistant has the reason.
2. If a recognition has worked since the start, the process publishes "offline" and ends with `os._exit(1)`. A normal exit would wait for the hanging thread; tested: it never ends.
3. If none has worked, it stays up with the problem on. Otherwise a broken driver would restart the container every few minutes, and the start-up grace period would show "no problem" each time.

While it stays up, readings fail at once without a new thread. Whatever else needs the recognition (test on the ROI page, model reload) gives up waiting after a few seconds with the same message. The two test routes also move off the event loop.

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

### D9: Work beside `publish-correct-readings`
The two changes must not be implemented at the same time. **This one should go first:** the rule "three readings agree" of the other one needs D1 and D2.

| Place | Here | There |
|---|---|---|
| `health.py` | reasons `image_repeated`, `value_not_stored`; ages instead of times | reason `value_lost` |
| `StateStore` | content in memory, error, retry (D4) | `last_reset`, damaged file, what `clear` keeps |
| `_read_once` | order of saving training images, worker thread | accept and publish steps |
| `_set_manual_value`, reset | answer on a storage error | what is published |
| `inference.py` | time of the current position, limited wait for the lock | read digit, confidence from shifted copies: 16 more runs per reading, no effect on the limit |

- **Repeated images there:** D2 offers "this image is new" for each reading. The other change then does not count a repeated image as an agreeing reading.
- **Consequence for tests:** with that rule a camera stub with one fixed file never gives a first value. The stubs then need changing bytes, for example a counter behind the end of the JPEG, or a value set by hand.

Order of the reasons with both changes: setup, camera address, failed pipeline, `value_lost`, `image_repeated`, rejections, age, `value_not_stored`.

## Risks / Trade-offs

- [Readings stop after the update where the reference is missing] → Intended; problem with the repair, upgrade note.
- [False alarm with cameras that take rare pictures] → The message names the setting; upgrade note.
- [A new reference image after a loss does not fit the old regions] → The hint asks to check them. The app cannot detect it.
- [A default replaces an unusable limit without the owner noticing] → Named in the log and on the Config page; until now the service did not work at all with such a value.
- [Ending the process during a false alarm] → 120 s per position against 10 ms; only once per start.
- [Code that relied on recognition blocking everything] → The processing lock still allows one reading at a time; model reloads hold the recognition lock.

## Migration Plan

No manual steps. An older version reads all files unchanged and ignores `*.damaged`. After a rollback the old behaviour is back.
