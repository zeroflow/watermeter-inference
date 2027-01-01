# Proposal

## Why

Setting up means setting the correction and then drawing about nine boxes by hand, and again after every move of the camera. The app can calculate the correction since `suggest-view`, and the same image shows where the dials, the digits and good markers are.

## What Changes

- New step **Find regions** on the ROI page, right after the camera. One button calculates the correction and looks for digits, dials and markers in the reference image. This is the default way in the setup; *Set up by hand* leads to the steps as they are today.
- The page shows the corrected image with all boxes and their names. The owner confirms, or says with one click which digit is D1 and which dial is A1. Boxes can be removed, added and drawn there.
- *Save all* saves correction, markers, digits and dials in one change. Before that nothing is saved.
- With saved regions, the page first says whether these still fit the image. Boxes that fit are kept unless the owner chooses the found ones.
- The page says how many digits and dials were found and asks to compare that with the meter. It never claims that they are all.
- If the correction cannot be calculated, for example on a meter without dials, only the digits are looked for, in the image as it is corrected now.
- The steps for correction, markers, digits and dials stay, with *Suggest*, drawing and the buttons for single pixels. Every box can be tuned there at any time.

## Capabilities

### New Capabilities

- `region-search`: how the app finds digits, dials and markers in the reference image, how the owner names and confirms them, and how everything is saved together.

### Modified Capabilities

- `admin-pages`: the setup offers the search after the camera, and the manual steps as the other way.

## Impact

- New module `region_search.py` (pure calculation). New script `static/find-regions.js`, so that `roi-config.js` does not grow further.
- Changes in `view_suggestion.py` (its dials and marks are used by the new module), `picture_geometry.py` (proportions of the corrected image), `view_change.py` (regions in the same save), `routes/roi.py`, ROI page, `pages.css`, README.
- New routes: `POST /api/roi/find-regions`, `POST /api/roi/setup`. The two previews of a region accept a correction that is not saved yet. Existing routes stay.
- No new setting, no new dependency, no new file under `/data`, no manual step after the update.

## Assumptions

- Boxes are shares of the corrected image, and all pictures are corrected by `picture_geometry.correct`: spec `view-correction`, `view_change.py`.
- With `alignment.method: features`, the default of new installs, the whole reference image aligns a picture. The two markers are used only if that fails (`image_pipeline._align`). With `template` they are the only alignment.
- The steps of the page wait for each other: without markers, digits cannot be opened (`waitsFor` in `roi-config.js`).
- A calibration belongs to the exact boxes of the dials (`calibrated_arrows._is_stale`), and collected images are raw and do not depend on boxes (spec `dial-calibration`).
- All measurements come from one type of meter with five digit wheels and four dials with red needles, and two cameras. Other types are **unverified**.

## Out of Scope

- Finding out the place value of a dial from its print, or the order from many images over hours.
- Digits that do not stand in windows of their own, LCD meters, dials without a coloured needle. They are drawn by hand.
- Finding regions without the owner, for example when the camera was moved.
- Separately fetched images (`images.process_separate`).
- Loading a new image from the camera as part of the search: it would replace the reference that readings are aligned with, before anything was confirmed.
