# Tasks

Start after `harden-behind-auth` is finished. Order follows the style guide.

## 1. Foundation

- [x] 1.1 Move the style guide to `docs/design/zaehlwerk.md`, replace its real meter readings with neutral examples and record the deviations D4, D7, D8 and D13; verify no private data is in the file
- [x] 1.2 Add `zaehlwerk.css`, `pages.css` and the B612 files with licence and checksums (D1, D3); verify a test that every font file referenced in the CSS exists and is served without login
- [x] 1.3 Load styles, favicon and fonts through `_theme.html` and version all page scripts (D2); verify a test that no template links an unversioned local asset or a third-party style, font or icon
- [x] 1.4 Map the old variables in `style.css` to the new tokens, remove gradients; verify with screenshots of all pages in both themes that nothing is unreadable
- [x] 1.5 Add the icon macros and remove all emoji from templates and scripts; verify a test that scans both for emoji
- [x] 1.6 Add the shared time and number scripts (D11, D14); verify tests for point, comma, invalid input and a time from another zone
- [x] 1.7 Add a contrast test for all token pairs in use, in both themes; verify it passes at 4.5:1 and 3:1

## 2. Home

- [x] 2.1 Return structured findings from `calculate_total` and store them in the service state (D6); verify tests for kind, position and expected value, and that notes, MQTT payloads and existing API fields are unchanged
- [x] 2.2 Add `reading_view.py` (D5); verify a table test over all service states for status order, texts and marked position, plus one that feeds every existing warning through it
- [x] 2.3 Test the register columns for 1 to 6 digits and 0 to 6 dials, a reading of 0, a rejected reading, a pending confirmation and a restart without images
- [x] 2.4 Rebuild `dashboard.html` and `status_fragment.html` with register and status line, and adapt `test_status_fragment.py`; verify exactly one status element in every state
- [x] 2.5 Add the enlarged view with "Send to labelling" (D7); verify in a browser that it survives a refresh and the image arrives in labelling
- [x] 2.6 Animate changed digits, announce changed status once and replace the status on connection loss (D7); verify in a browser, also with reduced motion
- [x] 2.7 Restyle the pipeline metrics below the status; verify they still load and stay open during a refresh
- [x] 2.8 Make `dashboard.auto_refresh_interval` effective (D8); verify tests for absent, valid, too small, too large and non-numeric values
- [x] 2.9 Adapt `scripts/dashboard_health_check.py`; verify it passes on a throwaway container
- [x] 2.10 Keep an unconfirmed value pending while the broker is offline and out of the stored state (D17); verify tests for the request after a reconnect, the time limit, and a restart while waiting and after confirm, decline, correct, timeout, manual value and reset

## 3. Navigation and shared controls

- [x] 3.1 Rebuild `_nav.html` as the rail and bottom bar (D15) and adapt `test_auth_nav.py`; verify at 1280 px and 360 px, with and without the Calibration entry
- [x] 3.2 Move theme and logout to Account; verify that a theme stored before the update still applies and that logout works
- [x] 3.3 Convert buttons, fields, messages and the connection and update banners on all pages, including login and setup; verify with the auth tests and by keyboard that focus is always visible
- [x] 3.4 Update the README on logout and theme; verify the described steps on a throwaway instance

## 4. Label

- [x] 4.1 Add undo, collision-safe names, `exclude` and `filename` to the label routes (D9); verify tests for label and delete undo with helper image, second undo, changed target, same names, path traversal and only skipped images left
- [x] 4.2 Rebuild the page with image, keypad, Undo and Skip (D10); verify in a browser: digits, NAN, dials, Backspace, suggestion, held key, touch
- [x] 4.3 Show the remaining images as numbers and remove the progress bars; verify they change after label, delete and undo
- [x] 4.4 Describe keys and undo in the README; verify against the page

## 5. Training and Explore

- [x] 5.1 Render both charts with the shared bars, NAN separate and small classes marked (D12); verify in a browser with an empty, a small and a large data set
- [x] 5.2 Split "Getting started" into introduction and "Add data", and order the page as data, parameters, run; verify that upload, generator and import work with and without data
- [x] 5.3 Show the training state beside the start button; verify idle, running, queued, failed and refused
- [x] 5.4 Convert models table, queue, logs and the Explore page, and move their styles to `pages.css`; verify every action once in a browser
- [x] 5.5 Close BL-65 as far as it is covered; verify the backlog entry names what remains

## 6. ROI, Calibration and Config

- [x] 6.1 Rebuild the ROI page with the image first and the steps as a list, keeping the element ids the scripts use; verify the full setup wizard on a throwaway instance (:8003)
- [x] 6.2 Draw the overlays as in D13 and replace question marks with "Not read yet"; verify on a bright and a dark image in both themes
- [x] 6.3 Show date and age of the reference image; verify a test for an existing and a missing file, and that it updates after "Reload image"
- [x] 6.4 Convert the MQTT step; verify that stored secrets can still be kept, replaced and cleared
- [x] 6.5 Convert the Calibration page with values side by side; verify with `test_calibration_page.py` and one calibration run
- [x] 6.6 Reorder the Config page, theme the editor and its plain text fallback, and add the refresh setting; verify that saving is possible only after a change
- [x] 6.7 Add "Correct the reading" with both values in the confirmation; verify point, comma, invalid input, decline, and no earlier reading

## 7. Integration check

- [x] 7.1 Delete `style.css`, the remaining `<style>` blocks and inline styles, and dead functions; verify a test that templates contain none and nothing refers to the old file
- [x] 7.2 Replace the README screenshot and texts with neutral data, and update BL-72 and BL-73; verify the links resolve
- [x] 7.3 Run unit, regression and integration tests and `ruff`; verify all pass
- [x] 7.4 Walk through every page on the debug instance (announce it first) in both themes at 1280 px and 360 px, with external hosts blocked; verify no console or policy errors and no horizontal scrolling. Done 2026-12-25: the debug instance was updated and its readings compared; the pages were walked through on a copy of its config and data with its own password, without broker and camera, because the login of the instance belongs to the maintainer
- [ ] 7.5 Maintainer check on a real phone and with the real meter: Home, 20 labels, one correction of the reading; verify the maintainer confirms it
