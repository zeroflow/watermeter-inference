# Design

## Context

`calibrated` reads the needle tip around a measured pivot. A dial without a calibration is read around the centre of its box, by the needle colour. The calibration needs at least 20 images in which the needles turn; the page suggests 24 hours.

Measured with archived images of one meter (875 and 895 images, calibrated on one set and tested on the other). "Wrong" is more than 0.015 m³ off the running median, "marked" means that Home names a contradiction between dials.

| Dials read by | Wrong | Wrong and not marked | Marked |
|---|---|---|---|
| Shipped dial model | 73 % | 14 % | 82 % |
| Needle colour, not calibrated, boxes of this meter | 0 % | 0 % | 43 % |
| Not calibrated, 48 shifted boxes (2 and 4 % of their size, other sizes) | 6 % on average, 88 % in the worst | up to 69 % | varies |
| Calibrated with the first 60 images | at most 0.1 % | at most 0.1 % | at most 0.1 % |
| Calibrated, the same 48 boxes | 0.1 % on average, at most 1 % | at most 1 % | 2 % on average |

## Goals / Non-Goals

**Goals:** a new user learns that the dials are not calibrated, what that means and what to do; no silent change for anybody else.

**Non-Goals:** better reading without a calibration; judging a finished calibration.

## Decisions

### D1: Only the shipped file changes

The new default stands in `config.yaml`, which is copied at the first start. The schema and all readers of the setting keep `model` for a missing one. A default in code would switch old installs whose config has no such line.

### D2: Reading goes on without a calibration, with a note

Even uncalibrated, the mode is far better than the shipped dial model, so readings count. Refusing them would leave a new install without any value for a day. The note on Home follows the pattern of the start models: beside the status, no finding, nothing for Home Assistant. It names the possible error, the state of the calibration (not started, collecting, running, failed) and links to it. It disappears when every dial has a calibration that fits its box.

### D3: Missing needle colour is said, not refused

With a black needle, the mode reads red print or noise: in a test with blackened needles 97 % of the values were wrong, often with a confidence above 0.8. Below 2 % of needle colour in a crop, the ROI page, the Calibration page and Home say so. The value itself stays, because refusing it would change existing installs in this mode.

### D4: No new setting

The limit of 2 % is a constant, because it decides about a note only.

## Risks / Trade-offs

- **[Wrong by 0.1 m³ until the calibration is done, also in Home Assistant]** The problem sensor stays off, and only Home marks it. → The digits of a new install come from a start model anyway, and the README says not to use the value before both are done.
- **[Calibrating black needles]** It can succeed on red print. → The page advises against it; refusing it is BL-145.
- **[Nobody calibrates]** → The note stays on Home.
- **[One meter only]** All numbers come from one meter with red needles. → Stated in the README.
- **[Installs that already use this mode]** They see the note if a dial has no fitting calibration. No reading changes.

## Migration Plan

None. Going back to an older image works: the value `calibrated` is known there.
