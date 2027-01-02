# Design

## Context

See `proposal.md` for the motivation. V is the brightness of a pixel in HSV, 0 to 255. "Contradiction" is how far a dial disagrees with the next faster one, in units of the dial. A1 is the slowest dial.

### Measured

Four views of one meter: October, December, 1 January (camera moved) and the current one. 160 images each, 110 for 1 January, spread over the whole time. Calibrated on one half and checked on the other, then the other way round; the table gives the average of both. Prototype outside the repo.

| Mean contradiction A1 / A2 / A3 | Current | December | October | 1 January |
|---|---|---|---|---|
| fixed 50 (today) | 0.025 / 0.088 / 0.083 | 0.023 / 0.017 / 0.044 | 0.023 / 0.014 / 0.047 | 0.282 / 0.042 / 0.054 |
| fixed 30 | 0.008 / 0.013 / 0.034 | 0.024 / 0.011 / 0.057 | 0.012 / 0.017 / 0.047 | 0.022 / 0.034 / 0.050 |
| **45 % of the needle** | 0.008 / 0.013 / 0.034 | 0.024 / 0.012 / 0.052 | 0.013 / 0.014 / 0.045 | 0.022 / 0.034 / 0.050 |

The next table has one direction only (calibrated on the first half):

| Mean contradiction A1 / A2 / A3 | Current | December | October | 1 January |
|---|---|---|---|---|
| fixed 40 | 0.018 / 0.048 / 0.046 | 0.023 / 0.013 / 0.046 | 0.011 / 0.013 / 0.041 | 0.024 / 0.058 / 0.050 |
| fixed 25 | 0.007 / 0.015 / 0.030 | 0.024 / 0.011 / 0.057 | 0.013 / 0.020 / 0.042 | 0.021 / 0.022 / 0.046 |
| 40 % of the needle | 0.007 / 0.014 / 0.030 | 0.024 / 0.011 / 0.055 | 0.013 / 0.015 / 0.043 | 0.021 / 0.020 / 0.048 |
| **45 % of the needle** | 0.008 / 0.013 / 0.031 | 0.023 / 0.012 / 0.050 | 0.013 / 0.013 / 0.042 | 0.023 / 0.051 / 0.049 |
| 50 % of the needle | 0.018 / 0.017 / 0.031 | 0.023 / 0.013 / 0.047 | 0.012 / 0.013 / 0.042 | 0.023 / 0.052 / 0.049 |
| 60 % of the needle | 0.019 / 0.059 / 0.044 | 0.023 / 0.016 / 0.044 | 0.011 / 0.013 / 0.044 | 0.024 / 0.059 / 0.053 |
| 35 % of the median of the whole crop | 0.011 / 0.013 / 0.031 | 0.023 / 0.012 / 0.052 | 0.013 / 0.014 / 0.042 | 0.021 / 0.020 / 0.049 |

On these images a fixed 30 is almost as good. The difference shows in darker ones. Images were darkened by calculation, so this is a **simulation**; a real dark picture also has more noise:

| Darkened to | Rule | Current | October |
|---|---|---|---|
| 75 % | fixed 50 | 0.298 / 0.266 / 0.200, most images unread | 0.076 / 0.118 / 0.096 |
| 75 % | fixed 30 | 0.021 / 0.054 / 0.053 | 0.012 / 0.013 / 0.042 |
| 75 % | 45 % of the needle | 0.012 / 0.024 / 0.040 | 0.013 / 0.013 / 0.042 |
| 50 % | fixed 50 | no calibration possible | 0.202 / 0.444 / none |
| 50 % | fixed 30 | 0.291 / 0.267 / 0.215 | 0.042 / 0.025 / 0.028 |
| 50 % | 45 % of the needle | 0.048 / 0.097 / 0.060 | 0.020 / 0.015 / 0.025 |

### The finished code

The tables above come from the prototype. The finished code was checked with 160 other images of each view; for 1 January there are no others, so those are the same. Both halves, average:

| Mean contradiction A1 / A2 / A3 | Current | December | October | 1 January |
|---|---|---|---|---|
| fixed 50 | 0.030 / 0.106 / 0.075 | 0.023 / 0.016 / 0.044 | 0.024 / 0.015 / 0.048 | 0.282 / 0.042 / 0.054 |
| fixed 30 | 0.011 / 0.020 / 0.034 | 0.024 / 0.009 / 0.058 | 0.014 / 0.019 / 0.048 | 0.022 / 0.033 / 0.049 |
| adapts | 0.012 / 0.019 / 0.034 | 0.024 / 0.011 / 0.052 | 0.014 / 0.015 / 0.046 | 0.022 / 0.033 / 0.050 |

- Calibrations made with the code before, read by both: 4720 readings, without `value_min` and with 30, none different.
- 90 other images in a row at night, 95th percentile of the change for A1 to A4: 0.014 / 0.015 / 0.020 / 0.032, the same as with fixed 30.
- 800 crops of the housing: none passes for a dial with a needle.
- Suggestion and search, 24 images each of October, December and the current view: a suggestion, four dials and five digits in all 72, as before. `dial_centres` found all four dials in 71, before in 64. 60 pictures of the housing, and 20 darkened to 60 %: nothing. Current view darkened to 60 %: 10 of 10, before none.

## Goals / Non-Goals

**Goals:** a dark picture is read as well as a light one without a setting; nobody's readings get worse through the update; calibration and reading never use different rules unnoticed.

**Non-Goals:** the best limit for every picture. Between 40 and 50 % the differences are small.

## Decisions

### D1 The limit is a share of the needle's own brightness, per image

1. Take the pixels with the needle's hue and saturation and V of at least 20.
2. Open them (3 x 3) and keep the largest connected spot, as `needle_mask` does.
3. Limit = 45 % of the 75th percentile of V in this spot, at least 25 and at most 50. Without a spot: 50.

- **The upper end is today's limit.** The mask can only gain pixels, and a light picture is treated as today.
- **The lower end** keeps out pixels so dark that hue and saturation are noise. With 20 instead of 25 the darkened images were read better, but one of 80 crops of the bare housing then passed for a needle (counting all pixels, see D5).
- **The 75th percentile** ignores the part that lies in shadow or under print. Over the images of a view it varies by 0.5 to 1.3 (standard deviation), so the limit varies by about 0.5.
- **Steady from image to image.** 90 images in a row at night, change of the value from one to the next, 95th percentile for A1 to A4: 0.128 / 0.015 / 0.154 / 0.080 with fixed 50, 0.014 / 0.013 / 0.025 / 0.021 with fixed 30, 0.016 / 0.013 / 0.025 / 0.023 with the rule.

Alternatives:

- *Share of the whole crop's brightness.* As good on these images, but it measures the face, not the needle: a dark face with a light needle would get the lowest limit for no reason.
- *Limit calculated once by the calibration and stored.* Equal in steady light. With the light reduced to 75 % after the calibration 0.021 / 0.069 / 0.040 against 0.012 / 0.023 / 0.038 per image. Dials without a calibration would need the rule per image anyway.
- *Fixed 30.* Simpler, but fails again in the next darker picture.

### D2 An unset limit is `None`, a set one is used as it is

`value_min: int | None` in `detect_color_mask`, `OpenCVArrowDetector`, `CalibratedArrowDetector`, `NeedleColour` and the functions of the calibration. `None` means the rule of D1. All places that read the config take `value_min` without a default. They do it through one helper, which replaces the repeated `get(..., 50)`.

The schema entry in `config_utils.py` stays an optional integer from 0 to 255, loses its `default: 50`, and says what happens without it. So does the comment in `config.yaml`. An owner who removed the comment sign from `value_min: 50` keeps 50: this cannot be told from a deliberate choice.

### D3 A calibration is read with the limit it was made with

The offsets of a calibration contain the error of the cut-off needle. Held-out images, existing calibration made with 50:

| Mean contradiction A1 / A2 / A3 | read with 50 | read with the new rule | new calibration, new rule |
|---|---|---|---|
| Current | 0.026 / 0.091 / 0.077 | 0.008 / 0.010 / 0.046 | 0.008 / 0.013 / 0.031 |
| December | 0.023 / 0.017 / 0.041 | 0.023 / 0.015 / 0.039 | 0.023 / 0.012 / 0.050 |
| October | 0.023 / 0.013 / 0.046 | **0.068** / 0.013 / 0.041 | 0.013 / 0.013 / 0.042 |
| 1 January | 0.296 / 0.047 / 0.058 | 0.106 / 0.031 / 0.045 | 0.023 / 0.051 / 0.049 |

The new rule would help old calibrations in dark views and harm a good one: in October A1 moved by 0.05 on average and contradicted three times as much. The spec promises that existing calibrations give the same readings. So each dial in `arrow_calibration.json` gets `value_min`: a number, or `null` for the rule of D1.

| Config | Dial in the file | Limit for this dial |
|---|---|---|
| set | any | the one of the config, as today |
| not set | no key (earlier version, made without the setting) | 50, as today |
| removed after the calibration | no key (earlier version, made with 30, for example) | 50, as today. Wrong, but the file cannot tell: see D4 |
| not set | `null` | D1 |
| not set | a number (calibrated while it was set) | this number |

- It applies to everything done with this dial: value, overlay, comparison of angles, and "no needle".
- A dial without a usable calibration is read by the fallback, with the limit of the config or D1.
- When a new calibration is compared with the present one, each is measured with its own limit. Otherwise the present one would look worse than it is.
- `CALIBRATION_VERSION` stays 1: an earlier version ignores the key. After going back, a new calibration is read with 50: October 0.059 / 0.015 / 0.046, current view as bad as before the update. The README says to calibrate again then.

### D4 The page names a calibration that cuts off a needle

Otherwise the owner of a dark picture never learns that one click helps. For a dial without the key and with no `value_min` in the config, the Calibration page compares both masks of the last image. If 50 removes at least 20 % of the needle, it names the dial and suggests calibrating again. Nothing is added to Home, status or MQTT, and no reading becomes slower.

Largest loss of a dial: current view 29 %, 1 January 26 %, December 12 %, October 10 %. The same hint covers a calibration that an earlier version made with a lower `value_min` that was removed since. The file does not say so, and the dial is read with 50 although its offsets were made for the lower limit. The test is the same, because the harm is the same: 50 removes part of the needle. README and the comment in `config.yaml` say to calibrate again after `value_min` was changed or removed.

The limit of 20 % lies between the two views that were read badly and the two that were not. Four views are few, so the text suggests and does not warn. With the finished code a dial is named in 100 % of the images of the current view and 95 % on 1 January, in none of October, and A4 in 7 % of December: there the note can come and go.

### D5 "No needle" counts the largest spot if the limit adapts

`lacks_needle` counts all pixels of the needle's colour, and the limit is 2 % of the crop. A darker limit admits more scattered pixels of print and dirt. Needles covered at least 10.5 %. Crops without a needle:

| | fixed 50, all pixels (today) | new rule, all pixels | new rule, largest spot |
|---|---|---|---|
| bare housing, 325 crops | 0.0 % | 0.4 % | 0.2 % |
| digits, 45 crops | 0.1 % | 0.4 % | 0.3 % |
| needle painted out, October, December, current, 120 crops | 0.6 % | 1.7 % | 0.6 % |
| needle painted out, 1 January, 28 crops | 2.2 %, 2 missed | 2.9 %, 11 missed | 1.8 %, none missed |

(Largest share of any crop.) At half the brightness no crop was missed with the largest spot either. On 1 January there is brown dirt on the dials, and painting over the needle smeared it, so this case is harder than a real one. With a set `value_min`, or a dial of an earlier calibration, all pixels count as today.

### D6 Suggestion: 50 first. Search for regions: the new rule

The limit is calculated once from the scaled image and then used as a number.

- **`suggest`** with an unset limit tries 50, and D1 only if that gives no suggestion. D1 alone refused 2 of 14 October images that work today. In sequence: October and December 14 of 14, current view 14 of 14 (13 today), and the 40 pictures of the housing refused.
- **`find_dials` and `dial_centres`** use D1. In 14 images of each view `find_dials` found four dials with both limits, at most 0.8 px apart. `dial_centres` found four in all 42, with 50 only in 39: this decides whether saved regions move along. In the 14 pictures of the housing both found none.
- Darkened to 60 %: a suggestion, four dials and five digits in 20 of 20 images, today in none.

A second try takes 1 to 2 s on the development machine, and under 0.1 s without needles in the picture. It happens only on request and where the answer is a refusal today.

### D7 Dials without a calibration change at once

There is no stored offset to protect, and a dark needle can be lost completely. Mean contradiction A1 / A2 / A3 with fixed 50 and with the rule: current 0.063 / 0.092 / 0.160 and 0.054 / 0.067 / 0.160; December 0.151 / 0.063 / 0.331 and 0.152 / 0.055 / 0.323; October 0.340 / 0.066 / 0.228 and 0.366 / 0.070 / 0.218; 1 January 0.072 / 0.313 / 0.140 and 0.061 / 0.274 / 0.123. So eight of twelve got better, one stayed the same and three got worse: two by up to 0.004, and October A1 by 0.026, within an error that only a calibration removes.

### D8 Cost

One mask takes 1.3 ms instead of 0.6 ms (crop of 290 x 290 pixels). The detector makes it once per dial and uses it for the value and for "no needle". Four calibrated dials take 7.5 ms instead of 6.6 ms, four without a calibration 18 ms instead of 12 ms. Correcting, aligning and cropping an image takes about 400 ms on the same machine.

## Risks / Trade-offs

- **[December A3 gets worse by 0.008]** (0.044 to 0.052; the 95th percentile stays at 0.10 to 0.11) → The average of the three dials changes from 0.028 to 0.029. 60 % of the needle would avoid it and lose much of the gain in the current view. Accepted, with a limit in task 4.1.
- **[The largest spot is not the needle]**, for example a red print → Today's reading also takes the largest spot for the needle, so this is not new. A wrong spot can only lower the limit from 50, to 25 at the least.
- **[One meter, one camera]** → The limit never rises above today's, existing calibrations do not change, and `value_min: 50` brings the old behaviour back.
- **[Dark pictures are only simulated]** → The lower end of 25 applies there. A darker picture fails as it does today.
- **[An owner calibrates again and does not like the result]** → The comparison with the present calibration stays, each with its own limit.

## Migration Plan

Pull the image. Nothing changes for calibrated dials until the next calibration. To go back: start the earlier image and calibrate again if it was done with this version.
