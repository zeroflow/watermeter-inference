# Design

## Context

- `PlausibilityChecker._first_value` is the only place where a reading becomes the first value (`publish-correct-readings`, D5). A model that repeats its mistake passes all its checks.
- `docker-init.sh` copies the start models once into the models folder, with their `metadata.json`. Existing installs keep that copy for good. Users can rename folders, edit the metadata or import models of any name.
- `reading_view.py` builds everything Home says, without a clock or a file. Exactly one status is allowed.
- `/api/mqtt/test` opens a TCP connection and never waits for the answer to the login. The service logs the reason of a failed connection and keeps nothing.
- `digit_contradicts` always has a previous value. It comes up when a digit was not read clearly, or the last wheel can be turning, and no whole number near the last value fits.

## Goals / Non-Goals

**Goals:** no wrong first value from a model that is known to be unreliable; every text on the way names the next step.

**Non-Goals:** judging the quality of own models; a new health reason; a setting to switch the rule off.

## Decisions

### D1: A start model is recognised by its weights

`start_models.py` holds the SHA-256 of the `.bin` file of every start model ever shipped, one per type. A model is a start model if its weights match. The size is compared first, so other models are never read. The result is remembered by path, size and modification time.

This works for copies in existing installs, after renaming, and with edited metadata, and never hits a trained model. A test compares the list with `pretrained/`: whoever replaces a start model has to **add** its hash, and the old one stays, because old installs keep the old file.

| Alternative | Why not |
|---|---|
| Name of the file or folder | Somebody can train or import a model with that name, and folders can be renamed |
| `notes` in `metadata.json` ("Bootstrap model ...") | Free text that can be edited or lost; `docker-init.sh` writes another one if the file is missing |
| New mark in `metadata.json` | Missing in all existing installs |
| Compare with the files in the image (`/app/digits/selected`) | Forgets the old models as soon as an image ships new ones |

What counts is the model path in the running config. The dial model counts only with `arrows_mode: model`, because the other modes do not use it.

### D2: The first value is refused, not delayed

`evaluate` gets `start_model`. Without a previous value it then returns a **rejection** with the finding `first_value_by_hand`, before all other checks. So the existing limits apply without new code: 10 rejections give `rejected_repeatedly`, otherwise `reading_too_old`.

- Meters without digits are exempt: the digit model reads nothing there.
- Training images are saved as before, because that happens after the verdict.
- Every text that explains when a first value counts (rejection, reset, lost value, before the first reading) gets the other rule. `HealthSnapshot` learns it for the hint of `value_lost`; the view gets it as an argument.
- After the value was entered, or with a stored one, nothing differs from an own model.

### D3: The note is not a status

The view gets the types that are read by a start model, and returns them as a sentence (`start_models`). The status fragment prints it as an own block under the status, with links to Config, Label and Training. It has its own class and not `wm-status`, so the one status, its announcement and the health result do not change. It disappears with the refresh after another model was activated.

"Setup is complete" gets the same information from the page route. The model list gets `start_model` per model from the route, not from `ModelManager.get_model`, whose result is written back when a model is archived.

### D4: The test logs in for real

`mqtt_login.py` connects and runs paho's own `loop()` in the worker thread until the broker has answered, the connection ends or 5 s have passed. `loop()` instead of `loop_start()`: no second thread and no automatic reconnect, so one press is one attempt. TCP connect has its own limit of 5 s, as today.

| What happens | Text |
|---|---|
| Accepted | Connection successful |
| Refused, 4 or 5, with a user name | The broker refused the login. Check the user name and the password. |
| Refused, 4 or 5, without one | The broker needs a login. Enter a user name and a password. |
| Refused for another reason | client ID, not available, protocol version: one sentence each |
| Connection ends, or bytes that are not MQTT | Something answers there, but not as an MQTT broker. Encrypted connections are not supported |
| Silence | No answer to the login within 5 s |
| No TCP connection | as today (U12 is out of scope) |

### D5: The service remembers why it is not connected

`MqttPublisher.connection_problem` is set by the callbacks of paho and by `start()` if the settings cannot be used, and cleared by a successful login and by `start()`. A refusal is not overwritten by the disconnect that follows it. The texts are fixed, from `mqtt_login.py`; of an exception only its type and, for system errors, the text of the operating system is used. So no user name, password or address can get in.

- Home: the reason becomes part of the finding "MQTT is not connected".
- MQTT step: `/api/mqtt/config` returns `connection: {connected, problem}`. The page shows the problem in its own line, also while the step is folded. After a save the new connection takes a moment, so the page asks again every 2 s, at most 10 times, until there is an answer.
- The check mark of the step still means "saved". Otherwise a broker that is off would block the end of the setup.

### D6: Advice for a digit that does not fit

- **`digit_contradicts`:** the text names what was read. The advice covers three cases: the digit is turning (wait), the image is clear but the value beneath it is wrong (labelling, training, activating), the last value is wrong (enter the right one). It never says that entering ends it. No memory of "was a value entered" is needed: this finding only exists with a previous value, so entering helps exactly if that value is wrong.
- **`digit_ambiguous`:** stays, with "To end this now, enter the value". With a value from just now only one number is in reach, so it is true. Checked with a test.
- **Rejections with a value** (too low, too high, too fast): after "If X is right, set it" follows the advice for a misread digit. The hint of `rejected_repeatedly` gets it too.

## Risks / Trade-offs

- **[Start model after the first value]** The normal rules apply, and they trust a mistake that repeats. Six agreeing readings that are too low move the value down, and too high ones move it up once the time since the last value allows it. → Known and wanted by the task; the note on Home stays as long as the start model is active. Reported as left over.
- **[Install on a start model without a stored value]** Now needs the value once, with `persistence.enabled: false` after every start, and shows a problem until then. → Wanted: the alternative is a value that is wrong about half of the time. Upgrade note.
- **[Rebuilt weights]** Somebody who converts a start model again gets another hash and no note. → Rare, and the same as today.
- **[Model being replaced while the recognition hangs]** The config already names the new model. → No reading works then, and the process restarts.
- **[Broker that closes instead of refusing]** Looks like "not an MQTT broker". → The text says "or expects an encrypted connection", and asks to check address and port.

## Migration Plan

None needed. Going back to an older image works: no file format changes.
