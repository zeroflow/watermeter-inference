# Design

## Context

See proposal.md for motivation. The source is the style guide "Zählwerk": a guide and a CSS file, handed over in `.ovis/` (`DESIGN-20261224-153240-54f60eaf.md`, `zaehlwerk-20261224-153240-691aa084.css`). That folder is ignored by git, so task 1.1 moves both into the repo.

Constraints from the code:
- Ten full pages share only two includes, `_theme.html` and `_nav.html`. `style.css` has about 2300 lines, and four pages and the navigation carry their own `<style>` block.
- Every push to `main` publishes `:dev`. A half-finished state must stay usable.
- Home swaps an HTML fragment every 5 s through htmx.
- Page scripts find elements by `id`; most of these ids can stay.

## Goals / Non-Goals

**Goals:** every page on the new tokens; the rule for the one status testable without a browser; the old stylesheet gone at the end.

**Non-Goals:** a build step, a component framework, rewriting the logic of `roi-config.js` or `training.js`.

## Decisions

### D1: Two stylesheets, and a bridge during the migration
`static/zaehlwerk.css` holds tokens, `@font-face` and shared components, close to the delivered file. `static/pages.css` holds what only one page needs. In the first step, `style.css` maps its old variables (`--primary`, `--bg-surface`, ...) to the new tokens, so pages not yet converted already have the new colours. Each page group deletes its old rules; the last one deletes `style.css`.

Alternative: convert everything in one commit. Rejected, because each push is published and the change is too large to review at once.

### D2: `_theme.html` loads all shared head assets
It is already in the head of every page and a test enforces that. It gets the stylesheets, font preload and favicon, all with `?v={{ build_id() }}`. Page scripts get the same suffix. Font files and htmx carry the version of their package in the file name instead: a preload only counts if its URL is the one in the stylesheet, and a stylesheet cannot contain the build id. Today only Home has it, so other pages could combine new HTML with cached CSS after an update.

The theme keeps its `localStorage` key and `data-theme` attribute. `auto` works with the delivered selectors.

The script that sets the theme is a file (`theme.js`) that blocks the parser before the styles, so the wrong theme does not flash and the content security policy needs no `unsafe-inline` for scripts. Styles keep it, because Monaco and htmx insert their own.

### D3: Fonts and icons
Four Latin WOFF2 files (B612 and B612 Mono, 400 and 700) from Fontsource 5.3.1 go to `static/fonts/` with the OFL text and checksums. Icons are a Jinja macro file with the Lucide paths in use and the ISC notice.

### D4: The register adapts to the number of positions
The delivered grid is fixed to 3 + 4 columns. It becomes a flex row of equal columns; the unit column has a margin for the decimal point. The digit size follows the roller width through container units, so 12 positions still fit on a phone. The number of decimals equals the number of dials, which gives the four decimals of the style guide on a meter with four dials.

- Rollers and evidence are two rows with the same columns. The rollers carry `role="img"`; the crops are buttons, which must not be inside an image.
- The whole evidence column is the button. It is at least 44 px wide on a phone for up to seven positions. With more it is as narrow as its roller, because all rollers must stay side by side.
- Where a column is narrower than 64 px, the place value is only in the enlarged view and in the name for screen readers. With more than seven positions on a phone, one line below the register says that there is no image yet.
- The value with its unit also stands as text next to the time.

### D5: A pure function builds the Home view
New module `watermeter/reading_view.py`: `build_view(state, accepted_value, config, health, mqtt_connected, published_value, confirmation)` returns columns, status and texts. The template only prints them. `WatermeterService.reading_view()` collects the inputs. No clock, file or global is used inside.

- **Roller:** digits of `previous_value`, the accepted baseline. While a confirmation is pending this is already the new value; the status then says that it does not count yet. A value with more digits than the meter gets extra rollers, so it is never cut.
- **Not always the value in Home Assistant:** the published value never goes down by itself (high-water mark). After the baseline moved down, Home Assistant keeps the higher value; the view reports that as a finding.
- **Evidence:** crop and class from `current_state["predictions"]`. If a value was corrected, the raw value is `corrected_from`. After a manual value, a reset or a failed reading the images can be older than the value; a note says so.
- **Status order:** health problem, then check, then reading in progress, then accepted. Order within "check": rejected or timed out, waiting for confirmation, no value or not read since the start, age unknown, MQTT disconnected, Home Assistant shows another value, possible leak, degraded pipeline, position findings, low confidence, other warnings.
- **Confirmation not sent yet:** `get_confirmation_status()` has a new field `sent`. While it is false the status says that the request goes out with the next connection (D17), instead of asking for an answer.
- **Reading in progress:** `processing` clears the warnings, but not the findings, because they still describe the value on show. A check therefore stays visible while the next reading runs, as the spec orders it; `view.reading` says that one runs. "No value yet" and "not read since the start" give way to "Reading now".
- **After a restart** the stored value is shown as "check" until the first reading. The health result has a grace period then and does not flag it.
- **MQTT disconnected** counts only if something depends on it: publishing is on, or readings are triggered over MQTT.
- **Manual value and reset** leave the status and warnings of the reading before. The service marks them as findings, so the view neither calls a typed value "read" nor shows warnings of a value that is gone.
- **Notes** need no action and are not findings: "A small step back was ignored" stands as the text under "Accepted". If something else needs a look, the note comes last in its list.
- **Accepted** needs a known good status. Any status the view does not know is a check.
- **No ages in the status texts,** because D7 announces every change. The view has the age as its own field, and `status.key` changes only when the state changes.

`current_state["total_value"]` keeps its meaning, because `/api/status` exposes it.

### D6: Structured findings next to the text notes
New module `watermeter/findings.py`. A warning stays a string, but can carry its facts: `note(text, kind, ...)` returns a `str` subclass with kind, position, value, neighbour and expected value. It equals and serializes like the plain text. So all functions that return warnings keep their signatures, and warnings and facts cannot drift apart. `calculate_total` returns `findings` beside `notes`. The expected value is the one the cascade already computes.

`set_warnings` stores warnings and `current_state["findings"]` together, in the service and in the confirmation manager. Each finding keeps its warning as `text`. The view turns findings into sentences.

Warning strings in MQTT, logs and the API stay as they are. A warning without a finding, or with a kind the view does not know, is shown as text with position ids replaced (`analog_1` becomes A1), so nothing is lost.

`/api/status` contains `findings` as a new field: it returns the whole state, and scripts get facts without parsing texts. MQTT does not get it.

Alternatives: parse the warning strings. Rejected, because a changed log text would silently break the UI. A second list beside every list of warnings. Rejected, because each of the seven sources would need a new signature and could forget one of the two.

### D7: Refresh, animation and announcements
- The register and status stay inside the htmx fragment. `dashboard.js` compares the old and new roller digits after the swap and animates only changed ones.
- The status has no live role inside the fragment, because each swap would announce it again. A visually hidden `role="status"` element outside it gets the text only when it changes. This differs from the style guide in the markup, not in the result.
- The enlarged view is a `<dialog>` outside the fragment, so a refresh does not close it. It holds "Send to labelling" with the existing endpoint.
  - The dialog keeps the image it was opened with and says when a newer one has arrived.
  - The endpoint stores every call as a new file, so the page sends an image only once. The helper image of the next dial goes along and is not offered for labelling itself.
- `connection.js` sets an attribute on `<html>` while the connection is lost; CSS then hides the status line and the age on Home. They stay hidden until a refresh has succeeded.
- If three refreshes in a row fail although `/health` answers, "This page is out of date" replaces the status. Otherwise Home would keep showing "Accepted" from the last good answer.
- After "Read now" Home asks every second until the reading is finished, whatever the interval is.

### D8: Refresh interval
`dashboard.auto_refresh_interval` (integer, schema entry exists) now takes effect. Default 5 when absent. Values from 2 to 60 are used; anything else counts as 5. The schema is not tightened, so existing files can still be saved. The Config page offers 5, 15, 30 and 60 s and saves through a small endpoint like the one for `arrows-mode`, `POST /api/config/refresh-interval`. An open page takes a new interval over when it is reloaded.

There is no "off", unlike today's checkbox: a page that silently stops would contradict the core value.

### D9: Undo and skip
File work is in the new module `watermeter/label_files.py`, runs in a thread and holds one lock.

- **Submit:** the image moves to its class as today. The helper image moves to `<type>/undo/` instead of being deleted. An existing file of the same name gets a numbered neighbour.
- **Delete:** image and helper move to `<type>/undo/`.
- After a successful submit or delete, everything older in `undo/` of both types is removed, so exactly one step can be undone and no trash piles up. A failed step keeps the previous undo.
- A move reserves its target exclusively before it renames, so it never overwrites, not even a file written at the same time. If the second of two moves fails, the first is taken back.
- The answer contains an `undo` object (type, name, stored name, label, helper, digest). `POST /api/label/undo` takes it, checks every path with `safe_subpath`, moves the files back and answers 409 if a source is missing or changed (digest) or a target exists. Then nothing is moved. No server state is needed, so undo survives a restart.
- Undo removes a class folder that it leaves empty: the digits training fails on a class without images.
- `next-image` accepts repeated `exclude` parameters; only the last 50 count. If only excluded images are left, it returns the one that was excluded first. After an undo, the page requests the restored image through `filename` (and `model_type`); 404 if it is gone.
- File names must be plain `.jpg` names. Errors name no server path.

Nothing scans `<type>/undo/`: training, statistics and duplicate checks read only `input` and `ground_truth`.

### D10: Keypad
One handler for keys and buttons. Digits: 0-9 and N save at once. Dials: the first press sets the whole number, the second the tenth and saves; comma and point are ignored; Backspace clears. Other keys: U undo, S skip, D delete, Enter accepts a suggestion. Key repeat and input during a request are ignored. The fixed delays of 300 and 500 ms go away.

- **Preload:** while an image is on show, the page already loads the next one, so a label costs one request. The label always goes to the image object on show, never to "the current one" of the server. A preloaded image that was labelled elsewhere meanwhile is refused by the server (404), and the page goes on.
- **Double tap:** an entry that began before the new image was visible for 250 ms is ignored, whether by key, mouse or touch. Nobody can have read the image by then, and nothing is delayed. Undo is exempt, because it is meant for the step before.
- **Shortcuts** do nothing with Ctrl, Alt or Meta, in a text field or while a dialog is open. Enter on a focused button presses that button.
- **An image that cannot be displayed** can be skipped or deleted, but not labelled.
- **A suggestion** that is not a valid class is not offered.
- **Undo after a reload:** the `undo` object is kept in `sessionStorage`, so it survives a reload and a new login in the same tab.
- **Counts** come with every image. After a step the page counts down itself until the next answer arrives. Images that arrive elsewhere show up with the next image.

### D11: Decimal fields
A shared helper in `static/number.js` parses point and comma and rejects everything else, including thousands separators. All decimal fields become `type="text" inputmode="decimal"`: learning rate, reading correction and ROI coordinates. Whole numbers stay `type="number"`.

### D12: Training page
Upload, generator and import leave "Getting started" and become an "Add data" section that is always reachable and collapsed when data exists. The minimum is one constant of 50 images, used for digits and for each whole-number group of dial values. The groups keep their expandable tenths without marks.

- **Mark:** the word "few" stands next to the count, because the check colour needs a word. A type without any image shows a sentence instead of ten marked rows.
- **Status beside the start button:** a refused start or a partly accepted matrix takes its place until the next attempt, with the state of the training as the last line. The refused jobs are listed.
- **Long lists:** the queue and the logs scroll inside. The list of models shows 15 and offers the rest; archived models come after the others, failed ones last.
- **Queue:** the API removes a job by position. The page looks at the queue again right before, so that it never removes another job.
- **Times of models:** the metadata has no zone. `GET /api/models` gains `created_at_zoned`, which reads it in the zone of the server (D14).

### D13: ROI overlays do not follow the theme
The style guide wants `cabinet` lines with a dark outline. The light theme's `cabinet` (`#1c5862`) is itself dark and vanishes on dark parts of a photo. The canvas therefore always uses the dark theme's value `#86c8d1` with a dark outline.

The name of a region stands on a dark plate above it. The overlay of the Calibration page uses the same colour; the source of the needle centre is written as text instead of being shown by four colours, one of them red.

The page is 1240 px wide instead of 1040 px, so that the image stays large beside the list of steps.

The age of the reference image comes from the modification time of `/data/reference_raw.jpg`.

### D13a: State of the ROI steps
One step is open at a time; it, "done", "open" and "locked" are derived from one place in `roi-config.js`. A locked step shows no controls. Saving a step opens the next unfinished one, or none, so changing one step of a finished setup leaves the others alone. A changed lens or rotation correction moves the image under the regions: they are kept, and markers, digits and dials are walked through again to be checked.

### D13b: Values from the server for corrections and calibration
`GET /api/accepted-reading` returns the value a correction replaces, written with one decimal per dial. `GET /api/calibration/status` compares the last image of each dial without and with its calibration (`readings`).

### D14: Times
The server renders `<time datetime="...">` with a zone offset and a readable fallback; a small script formats it in the browser's zone. Ages still come from the server, as `dashboard-health` requires.

### D15: Navigation
The rail has the pages plus Account. Theme (Auto, Light, Dark) and logout are on the Account page. On phones the rail is a bottom bar; its seven entries at most fit 360 px with 44 px targets.

### D16: Destructive actions
Red is reserved for decimals, so delete buttons are neutral and always ask first, naming what is deleted. The label page is the exception: it has undo instead.

### D17: A value that waits for a confirmation
- **Broker offline:** the reading stays pending, and the request is kept and sent once after the next connect, after the subscription for the answers. The time limit runs from the reading, not from the reconnect, so an outage blocks new readings no longer than a missing answer does. Before, the value was accepted while the status said that it waited. An installation that asks for confirmation but never has a broker now discards uncertain readings instead of accepting them.
- **Restart:** `state.json` keeps the last confirmed value until the waiting one is confirmed or corrected. After a restart the waiting value is gone, and the next reading is checked and asked again. Alternative: storing the waiting value too. Rejected, because the next reading replaces it anyway. The file keeps its shape, so older versions read it and older files stay valid.
- **Answers that are not understood** no longer stop the time limit. Before, a typing error such as `correct:12,4` made the reading wait forever.

### D18: Classes without images
Moving or deleting the last image of a class leaves an empty folder, and `ImageFolder` refuses it, so digit training failed. Training leaves such classes out and names them in the log. That also covers folders emptied by hand or by an older version, which removing the folder in the bulk actions would not. Skipping is safe: the class order is stored in the metadata of the model and used for recognition. The benchmark used a fixed list of digits and now uses the list of the model too.

## Risks / Trade-offs

- [The rollers show a value that differs from the crops after a rejection] → Intended. The status names both values.
- [A finding is lost when texts are restructured] → Unknown warnings are printed as text; a test feeds every existing warning through the view.
- [The one status hides a second problem] → Further findings are listed below the first.
- [Users miss logout in the navigation] → Account is on every page; the README mentions it.
- [`:dev` users see mixed pages during the migration] → The bridge keeps old pages usable; releases are tagged only after the last group.
- [Old browsers without container units] → A fixed fallback size applies.

## Migration Plan

No data migration. Rollback is the previous image. It ignores `<type>/undo/`; at most one image and its helper per type stay there.

## Open Questions

- Is 50 the right minimum per class? It is one constant and can change after the first look at real data.
