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

### D3: Fonts and icons
Four Latin WOFF2 files (B612 and B612 Mono, 400 and 700) from Fontsource 5.3.1 go to `static/fonts/` with the OFL text and checksums. Icons are a Jinja macro file with the Lucide paths in use and the ISC notice.

### D4: The register adapts to the number of positions
The delivered grid is fixed to 3 + 4 columns. It becomes a flex row of equal columns; the unit column has a margin for the decimal point. The digit size follows the roller width through container units, so 12 positions still fit on a phone. The number of decimals equals the number of dials, which gives the four decimals of the style guide on a meter with four dials.

### D5: A pure function builds the Home view
New module `watermeter/reading_view.py`: `build_view(state, accepted_value, config, health, mqtt_connected)` returns columns, status and texts. The template only prints them.

- **Roller:** digits of `previous_value`, the accepted baseline. This is also the value published to Home Assistant, except while a confirmation is pending; then the status says that it is not sent yet.
- **Evidence:** crop and class from `current_state["predictions"]`. If a value was corrected, the raw value is `corrected_from`.
- **Status order:** health problem, then check, then reading in progress, then accepted. Order within "check": rejected, waiting for confirmation, MQTT disconnected, possible leak, degraded pipeline, position findings, low confidence, other warnings.
- `processing` clears the warnings today. While it is set, the view shows "Reading now" and keeps the register.

`current_state["total_value"]` keeps its meaning, because `/api/status` exposes it.

### D6: Structured findings next to the text notes
`calculate_total` returns `findings` beside `notes`: kind, position, value, neighbour, expected value. The expected value is the one the cascade already computes. `process_reading` stores them, together with rejection and low-confidence findings, in `current_state["findings"]`. The view turns them into sentences.

Warning strings in MQTT, logs and the API stay as they are. A warning without a finding is shown as text with position ids replaced (`analog_1` becomes A1), so nothing is lost.

Alternative: parse the warning strings. Rejected, because a changed log text would silently break the UI.

### D7: Refresh, animation and announcements
- The register and status stay inside the htmx fragment. `dashboard.js` compares the old and new roller digits after the swap and animates only changed ones.
- The status has no live role inside the fragment, because each swap would announce it again. A visually hidden `role="status"` element outside it gets the text only when it changes. This differs from the style guide in the markup, not in the result.
- The enlarged view is a `<dialog>` outside the fragment, so a refresh does not close it. It holds "Send to labelling" with the existing endpoint.
- `connection.js` sets an attribute on `<html>` while the connection is lost; CSS then hides the status line on Home.

### D8: Refresh interval
`dashboard.auto_refresh_interval` (integer, schema entry exists) now takes effect. Default 5 when absent. Values from 2 to 60 are used; anything else counts as 5. The schema is not tightened, so existing files can still be saved. The Config page offers 5, 15, 30 and 60 s and saves through a small endpoint like the one for `arrows-mode`.

There is no "off", unlike today's checkbox: a page that silently stops would contradict the core value.

### D9: Undo and skip
- **Submit:** the image moves to its class as today. The helper image moves to `<type>/undo/` instead of being deleted. An existing file of the same name gets a numbered neighbour.
- **Delete:** image and helper move to `<type>/undo/`.
- Each submit or delete first empties `undo/`, so exactly one step can be undone and no trash piles up.
- The answer contains an `undo` object (type, name, stored name, label). `POST /api/label/undo` takes it, checks every path with `safe_subpath`, moves the files back and answers 409 if the source is missing or the target exists. No server state is needed, so undo survives a restart.
- `next-image` accepts repeated `exclude` parameters, at most 50. If only excluded images are left, it returns one of them. After an undo, the page requests the restored image through `filename`.

Nothing scans `<type>/undo/`: training, statistics and duplicate checks read only `input` and `ground_truth`.

### D10: Keypad
One handler for keys and buttons. Digits: 0-9 and N save at once. Dials: the first press sets the whole number, the second the tenth and saves; comma and point are ignored; Backspace clears. Other keys: U undo, S skip, D delete, Enter accepts a suggestion. Key repeat and input during a request are ignored. The fixed delays of 300 and 500 ms go away.

### D11: Decimal fields
A shared helper in `static/number.js` parses point and comma and rejects everything else, including thousands separators. All decimal fields become `type="text" inputmode="decimal"`: learning rate, reading correction and ROI coordinates. Whole numbers stay `type="number"`.

### D12: Training page
Upload, generator and import leave "Getting started" and become an "Add data" section that is always reachable and collapsed when data exists. The minimum is one constant of 50 images, used for digits and for each whole-number group of dial values. The groups keep their expandable tenths without marks.

### D13: ROI overlays do not follow the theme
The style guide wants `cabinet` lines with a dark outline. The light theme's `cabinet` (`#1c5862`) is itself dark and vanishes on dark parts of a photo. The canvas therefore always uses the dark theme's value `#86c8d1` with a dark outline.

The age of the reference image comes from the modification time of `/data/reference_raw.jpg`.

### D14: Times
The server renders `<time datetime="...">` with a zone offset and a readable fallback; a small script formats it in the browser's zone. Ages still come from the server, as `dashboard-health` requires.

### D15: Navigation
The rail has the pages plus Account. Theme (Auto, Light, Dark) and logout are on the Account page. On phones the rail is a bottom bar; its seven entries at most fit 360 px with 44 px targets.

### D16: Destructive actions
Red is reserved for decimals, so delete buttons are neutral and always ask first, naming what is deleted. The label page is the exception: it has undo instead.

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
