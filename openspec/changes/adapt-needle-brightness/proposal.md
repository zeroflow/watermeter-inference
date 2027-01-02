# Proposal

## Why

The needle is told from the dial by its colour, and pixels darker than a fixed limit (`value_min`, 50 of 255) do not count. In a dark picture this removes the tip of the needle where it crosses a printed number, and the sides of the needle are then read as the tip. In two of four camera views of one meter the limit removed up to 29 % of a needle. The slowest dial of one of them contradicted its neighbour by 0.28 on average, without any warning.

## What Changes

- If `inference.opencv_arrows.value_min` is not set, the limit follows the brightness of the needle in each image: 45 % of it, at least 25 and never above the present 50.
- A `value_min` in the config keeps its exact meaning, 50 included.
- A calibration remembers the limit it was made with and is read with the same one. Existing calibrations are therefore read as before. The new limit starts with the next calibration.
- The Calibration page says when an existing calibration cuts off a good part of a needle, and that calibrating again helps.
- *Suggest* on the ROI page tries the present limit first and the new one if that gives no result. *Find regions*, and the check whether saved regions moved along, use the new one.
- Dials that are read without a calibration use the new limit at once. Their values can change a little with the update.

## Capabilities

### New Capabilities

- `needle-recognition`: which pixels count as needle, how the limit adapts to dark pictures, and what still counts as "no needle".

### Modified Capabilities

- `dial-calibration`: a calibration is read with the limit it was made with; the page names a calibration that cuts off a needle.
- `view-correction`: a correction can also be suggested for a dark picture.
- `region-search`: dials are also found in a dark picture.

## Impact

- Code: `opencv_arrows.py` (the rule), `arrow_calibration.py`, `calibrated_arrows.py`, `view_suggestion.py`, `region_search.py`, `inference.py`, `routes/calibration.py`, `routes/roi.py`, `config_utils.py` (schema), `calibration.js`, the comment in `config.yaml`, README.
- `arrow_calibration.json`: each dial gets the key `value_min`. `CALIBRATION_VERSION` stays 1, and earlier versions can read the file.
- No new setting, route or dependency. No manual step after the update.

## Assumptions

- The limit is used only through `detect_color_mask`. Its callers are `needle_mask`, `background`, `lacks_needle`, `OpenCVArrowDetector`, `_needles`, `_strokes` and `_missed_dials`: searched for the function and for `value_min`.
- No code writes the default of the schema into a config. An install that set nothing has no `value_min` in its file: `fill_empty_sections` only makes empty sections, and the line in the shipped `config.yaml` is a comment.
- A calibration does not record its colour settings today, and a changed `value_min` does not make it outdated. `settings` in `compare_readings` is only a list of arguments.
- All numbers come from one meter with red needles on a light face and one camera. Other meters, needle colours and dark faces are **unverified** with real images.

## Out of Scope

- `saturation_min` and `hue_ranges`. A higher saturation limit was no better.
- The single outliers of up to 0.3 on A2 in the current view. They also occur with a fixed limit of 30.
- The shadow beside a needle, dirt on the dial, and needles without a colour of their own.
- Calibrating again by itself after the update.
