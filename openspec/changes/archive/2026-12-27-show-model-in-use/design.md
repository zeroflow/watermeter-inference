# Design

## Context

- `ModelManager.get_active_model` returns the name in the config path. Its users are `GET /api/models` and the two sensors.
- `reload_config` sets the new config first and loads the models last. If a recognition hangs, the config is saved, but the old models go on reading. So the config can be ahead of what reads.
- An unknown `arrows_mode` is read by the dial model, but the Training page then says that the needles are read, because it compares the text of the setting.

## Goals / Non-Goals

**Goals:** one source for "what reads"; no manual step after an update.

**Non-Goals:** other changes to the model list, the setup or the loading.

## Decisions

### D1: The inference service says what reads

`InferenceService.reader()` derives the method (`model`, `opencv`, `calibrated`) and the name of the model from the loaded object itself. Nothing is stored beside it, so a request never sees the name of one and the object of another. It takes no lock, so it answers while a recognition hangs. The API, the sensors and the log use this. `get_active_model` becomes `get_configured_model`, because that is what it returns.

Looking at `arrows_mode` in `get_active_model` would be a smaller change, but it is wrong for a refused model, a missing file, an unknown mode and a change that waits for a restart.

The log line becomes, for example, `digits: model_abc, dials: calibrated needle`, with `nothing` for a missing reader.

### D2: Three states of a model

| State | When | Button | Delete |
|---|---|---|---|
| Active | it reads | *Active*, disabled | disabled |
| Selected, needles are read | in the config, method is not `model` | *Selected*, disabled | disabled |
| Selected, does not read | in the config, method is `model`, but refused or not loaded | *Activate* | disabled |
| Other | | *Activate*, or *Select* for a dial model while the needles are read | possible |

The row of a selected model says "Selected, not in use". Failed and damaged models keep having only *Log* and *Delete*.

*Activate* stays possible for a refused model: the route already loads the files again, so the user can repair `metadata.json` and try again without a restart.

### D3: The line above the list

It has one part for the digits and one for the dials:

- "Active: digits model_abc, dials model_xyz", as before, if models read both.
- "Active: digits model_abc, dials calibrated needle". The names of the methods are those of the ROI page.
- "No model reads the digits." follows if the one in the config cannot be used, with the reason (`refusals`), or "model_abc is selected, but its file is missing or was not loaded."
- "model_new is selected and is used after a restart." follows if a saved change could not be loaded.

The sentence about the needles and the way to "Trained model" stays, but the script shows it by the answer of the API. The template no longer decides it.

### D4: Selecting a dial model does not switch the method

The message is: "model_xyz is selected. The dials are still read by the calibrated needle. To use it, choose “Trained model” in the Dials step of the ROI setup."

- Switching silently was ruled out: the values could jump, and a calibration would be out of use without anybody asking for it.
- Disabling the button was not chosen: a user who wants to switch should select the own model first. Otherwise the start model reads until the second step.

### D5: The selected dial model cannot be deleted on the page

"Trained model" on the ROI page needs it. Without the file every reading would stop after the switch, also for the digits. To delete it, select another one first. The cost: a single dial model stays on disk, a few MB to about 100 MB. The README says it.

### D6: Home Assistant

`active_arrows_model` shows the name of the model, "Calibrated needle" or "Needle colour". Id, name and topic stay, so the history does too. "Unknown" was not chosen for the needle modes: it looks like a fault.

The value goes out with the next accepted reading, so it names what read the published value. After a change it is old until then. A refused model stops all readings, so the last text stays, and the problem sensor is on.

### D7: API

`GET /api/models`:

| Field | Value |
|---|---|
| `active_models` | as before, but the name only if the model reads; otherwise `null` |
| `configured_models` (new) | what `active_models` was before |
| `readers` (new) | per type `method` (`model`, `opencv`, `calibrated`, or `null` if nothing reads) and `problem` (text or `null`) |

`active_models` could already be `null`, so clients have to handle it. Keeping the wrong value under this name was not chosen: every other client would go on showing it.

`POST .../activate` still answers 200 with `success: true` when the config was saved, and has `in_use` and a `message` that is true for each case. If the model reads, message and page say the same as before. Otherwise the page shows the message, as an error if the model was refused.

### D8: Other places

- **Find wrong labels** runs with the needle detection too. Its texts say "The reading disagrees with the label" and "Read 3.4" instead of naming a model. No API change.
- **Start models:** the notes on Home and in the setup already look at the mode. An unknown mode counts as `model` from now on, as in the reading.

## Risks

- [A test or tool relies on `active_models.arrows`] → `configured_models` has the old value; README names it.
- [An automation compares the text of the sensor] → upgrade note in the README.
- [Names of the methods drift apart between ROI page, Training page and sensor] → a test compares them.
