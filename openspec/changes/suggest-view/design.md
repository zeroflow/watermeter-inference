# Design

## Context

See `proposal.md` for the motivation. All pictures below show one type of meter, in five camera views: four of one camera with 1600 x 1200 pixels (October, December, 1 January before and after the camera was mounted straight), and the test picture of this repo (640 x 480, much stronger lens distortion). Distances are in pixels of a picture whose longer side is 1600.

The app corrects the lens first, with one coefficient and a focal length of one image width, and then rotates on a canvas that grows. Boxes are shares of this last picture.

### What the calculation finds

The finished code, with the method of D1 and the limits of D2:

| Pictures | Number | Result |
|---|---|---|
| archive, meter visible | 297 | all solved, direction always sure; angle at most 0.1° from the usual one of its view where the camera stood still |
| archive, only the housing visible | 40 | all refused |
| turned by 10 angles, border black, grey or smeared | 180 | all solved; the right angle in 155, in 25 the direction was unsure and the page says so (24 of them with a smeared border); never a wrong angle that seemed sure |
| reduced to 1280, 1024, 800, 640 and 320 pixels | 30 | all solved |
| 45 more images of 1 January, reduced to 640 and 320 pixels | 90 | all solved at 640; 4 of 45 refused at 320 |
| strong JPEG compression, blur of 3 px, 1.8 times as bright | 24 | all solved |
| only 2 or 3 of the 4 dials visible | 12 | all solved, two dials less exactly |
| only 1 dial visible | 6 | all refused |
| half as bright or darker, no colour, strong noise, blue or black needles | 48 | all refused: no needles |
| blur of 6 px or more | 12 | 9 refused; 3 gave lens and tilt, but had no lines for the angle |
| upper half cut off, so that the centre of the picture is wrong | 6 | all refused (a drawn one was solved with a wrong lens value) |
| drawn dials with 8, 9, 11, 12, 16, 20 or 24 marks, or with marks out of place | 11 | all refused |
| red spots with random marks | 30 | all refused |
| photos without a meter | 3 | all refused |
| drawn meter with 10 marks; test picture of this repo | 2 | both solved |

### What tilt is good for

| View | Tilt found | Remaining error without / with tilt | A dial left out, without / with | by hand |
|---|---|---|---|---|
| October, December | 0.6° | 0.9 / 0.9 px | 0.6 to 0.7 / 0.7 to 0.8 px | 2.6 px |
| 1 January, before | 0.6° | 1.0 / 1.0 px | 0.7 / 0.8 px | 0.6 px |
| 1 January, after | 5.5° | 1.4 to 1.6 / 0.9 px | 1.4 / 0.7 px | 2.7 px |

Below one degree, tilt improves nothing. At 5.5° it halves the error, and without it the lens value is wrong as well (-0.12 instead of -0.21).

### What happens to the boxes

Each box was carried from the picture corrected by hand to the picture with the suggested values. 15 images per view:

| View | Centre of the dial moves within its box by | Digits read as before | Dials contradict each other, before / after |
|---|---|---|---|
| October | 0.3 % of its width | 43 of 45 | 0.23 / 0.25 |
| December | 0.3 % | 45 of 45 | 0.15 / 0.15 |
| 1 January, after | 0.3 % | 45 of 45 | 0.13 / 0.08 |

The images of October have unclear digits (lowest confidence 0.52 before and after). The dials were read by the needle colour, without a calibration. So the correction does no harm here; whether it helps is open.

## Goals / Non-Goals

**Goals:** a suggestion is either right or not made; no picture changes for anybody who does not use the new setting; a correction never leaves wrong boxes without a word.

**Non-Goals:** lens models with more than one coefficient; a faster calculation.

## Decisions

### D1: The marks give the shape, the lines only the side

`view_suggestion.py`, a pure function: picture and needle colour in, result or reason out. No file, no config, no service.

1. The picture is scaled to a longer side of 1600, so every limit in pixels holds for all sizes.
2. Needles: spots of the needle colour with the shape of a needle. The colour comes from `inference.opencv_arrows`, as for reading.
3. Marks: small dark strokes around a needle that point to a common centre and have the same distance to it. At least 5 make a dial.
4. One least-squares fit over all dials: lens, two tilt angles, rotation, and centre and radius of each dial. Every mark has to lie at a multiple of 36°, and every zero points up. It starts at three angles, because the marks fix the rotation only modulo 36°.
5. Lines: straight edges near the dials, from 1.25 to 5 radii away from a centre, corrected by the result of step 4. Marks and needles themselves are left out: in a drawn meter without any print they seemed to give a direction, and it was wrong. Of the five angles that the marks allow within 180°, the one is taken where most lines are level or upright. Long lines are cut to 1.2 radii and count by their length.

Step 5 differs from the spike, which searched the angle with the lines first. Long edges outside the meter misled that: with a smeared border around a turned picture, 24 of 60 were off by 72° although the marks fitted perfectly. With the short lines near the dials it was none of 255 altered pictures; where edges outside the meter have too much weight, the result is "unsure".

The fit uses `scipy.optimize.least_squares`. An own solver would save no dependency, because scipy is in the image, and would have to be tested. `requirements.txt` names it, so that it does not vanish with a later scikit-learn.

Dials and boxes of the config are not used. So it works before anything was drawn.

### D2: When nothing is suggested

| Reason | Limit | Good pictures / bad ones that it catches | Text |
|---|---|---|---|
| no needles | fewer than 2 | 2 to 6 / 0 or 1 | "No suggestion. Fewer than two needles were found. The dials have to be visible and lit, and the needles need the colour that is set for them, which is red unless you changed it." |
| no scale | fewer than 2 dials with 5 marks | 2 to 4 / 0 or 1 | "No suggestion. The scale marks of at least two dials have to be visible and sharp." |
| no clear result | fewer than 14 marks fit | 16 to 40 / 4 to 13 | "No suggestion. The scale marks do not give a clear result. This works for dials with ten marks from 0 to 9. Set the values by hand." |
| | less than 80 % of the marks fit | 93 to 100 % / up to 63 % | the same |
| | error above 1.5 px | 0.7 to 1.2 / 1.6 to 2.3 | the same |
| | uncertainty of the lens above 0.035 | up to 0.017, with two dials 0.027 / 0.041 and more | the same |
| | lens beyond -1 to 1, or tilt above 15° | -0.85 to -0.14, 7° / 6175, 26° | the same |

A picture is refused if any row applies. No single one is enough: in a photo of a building all marks "fitted", with a lens value of 6175. The error is always judged with tilt in the fit, because a tilted view is no bad picture.

The angle is **unsure** if fewer than three lines were found, or if the best angle has less than 1.5 times the support of the next one. In the archive every direction was sure. Then the values are suggested, the angle next to the present one is taken, and the page says: "The direction is unsure. Turn the image until the digits are upright." with a second button *Turn by 36°*.

A mirrored picture is not noticed: lens, tilt and rotation are right for it, and the preview shows mirrored digits. A scale with 20 marks is refused, although the fit would be right.

### D3: Which side is up

The result nearest to the rotation on the slider is taken, and *Turn by 180°* is always there. Both buttons only move the rotation slider. Tilt comes before the rotation (D4), so it stays right.

Ruled out: to let the digit model decide. At the first setup there are no boxes for it, and later the present rotation already decides. A search for digits in the whole picture would be much work for one click that is needed once.

### D4: Tilt in the pipeline

`picture_geometry.py` becomes the only place that corrects a picture: `correct(image, view)` with a `View` of lens, tilt and rotation. `_apply_geometry`, `_load_corrected_reference` and both previews use it, so they cannot drift apart. The reading, the calibration, the labelling of the archive, the one-shot command and the scripts get it through the pipeline.

Order: lens, tilt, rotation. This is the order of the fit, and the rotation stays a turn in the picture.

- Without tilt, the two functions of today run with the same arguments. Same pixels.
- With tilt, tilt and rotation are one perspective step after the lens, on a canvas that holds all corners. One step less than one each, so the picture is not blurred twice. 53 ms instead of 48 ms.
- **Limits with tilt**, checked before anything is calculated: every corner has a divisor above 0.2 (1 in the middle, 0 at the horizon), no side of the canvas is above 2.5 times the longer side of the image, and it has at most 5 times its pixels. Measured with the finished code for tilts of 2, 5, 10 and 15°, lens values from -1 to 1 in steps of 0.01, all rotations and six image sizes: 97.5 % of 1.39 million combinations work. The refused ones all have a lens value with which the lens step itself fails: OpenCV then shrinks the whole picture to 0.38 of its size or less, for example with -0.5 at 1600 x 1200. Such a picture is of no use without tilt either, so the calculation returns "no clear result" for it.
- A refused combination answers 422 with a sentence, in the preview and when saving, and nothing is stored. From a config edited by hand it is a recorded failure of each reading, `impossible_tilt`, like a failed alignment: Home and the health result name the settings, and no value is taken. `config_check.py` checks only the range of -30 to 30, because the limit depends on the size of the image, which it does not know.
- Without tilt there is no limit, as before.
- The canvas at 15°: up to 1842 x 1300 pixels for 1600 x 1200 at 15° in one direction, 2159 x 2043 with a rotation of 45° and 10° in both directions.

| Setting | Meaning | Default and when absent | Schema in `config_utils.py` |
|---|---|---|---|
| `detection.tilt_x` | degrees around the horizontal axis | 0, not written if 0 | number, -30 to 30 |
| `detection.tilt_y` | degrees around the vertical axis | 0, not written if 0 | number, -30 to 30 |

`config_check.py` gets the same range and demands a finite number, because the calculation fails at large angles. As for every unusable setting under `detection`, no reading starts until it is corrected. Two flat numbers instead of a section, like their neighbours.

The cache key of the feature aligner gets the whole `View`.

Tilt is suggested only from 2° on, and the lens value then belongs to it. Below, lens and rotation come from a fit without tilt: it is as good there (see the table), and the picture needs no perspective step. The values are rounded to the steps of the sliders (0.1°, 0.01, 0.1°), so what is shown is what is saved. That costs about 1 px at most where the dials are.

### D5: The calibration knows the tilt

`Picture` gets `tilt_x` and `tilt_y`, each 0 if missing. That is exact and not a guess: a calibration without these keys was made by a version without tilt. So existing calibrations stay valid, and one without tilt is outdated once tilt is set. `mismatch` compares them like rotation and lens, with the same reason "settings". The texts say "Rotation, lens or tilt".

Collected and archived images are raw and stay usable. After saving, the page offers *Calibrate now* as today.

### D6: Saving, and what happens to the regions

`POST /api/roi/view` takes rotation, lens and tilt, and saves everything in one change of the config. The four existing routes for rotation and lens call the same function with the other values from the config, so there is no way around it.

If regions are saved:

1. The dials are searched in the reference image, before the config is locked. Their centres are points of the raw image, so they do not depend on any setting.
2. Each box is carried from the old picture into the new one: its centre exactly, its size by the local scale, width and height swapped if it turned by about 90°.
3. **Confirmed:** every saved dial box has a found dial whose centre is at most 0.3 of the box size from its own, and no two share one. Then all regions are saved as carried. The marker images are cut anew at their new places.
4. **Otherwise** the numbers stay, and `detection.regions_to_check` lists the regions that are saved.

Why not always carry them: after the camera was mounted again and a new reference image was taken, the boxes still have the numbers of the *earlier* picture. Carrying them would then move them away. The dials tell the two cases apart:

| Boxes | Worst dial after carrying, in box sizes |
|---|---|
| belong to this reference image (3 pairs) | 0.05 to 0.15 |
| belong to an earlier camera position (6 pairs) | 0.60 to 3.14 |

In the second case the unchanged numbers were 0.15 to 0.66 off, so they are a start for drawing, not more.

A change without any effect on the picture changes no region. Without dial boxes, without two found dials, or for a manual change on a meter without dials, step 4 applies: the numbers stay as today, but it is remembered.

`regions_to_check`: list of `markers`, `digits`, `analogs`; default and when absent: nothing to check; schema: array of these three words. It is in `config.yaml` because it has to change together with the boxes. Saving or deleting a region removes its entry, and the list goes when it is empty. The ROI page shows these steps with "Check", also after a reload. Readings go on: the numbers can be right, and stopping would be worse than today. Home gets a note, "The boxes may not fit the image", with a link to the ROI page. The status stays as it is; a wrong box shows itself by rejected readings.

The search for dials runs before the config is locked. While it is locked, the reference image is compared with the one that was searched (time, size, file), and the boxes are read from the config anew. If the image was replaced, or dial boxes were saved meanwhile, the search is repeated, three times at most; then the save is refused and nothing has changed.

If storing a marker image fails, or the config after it, the earlier marker images are put back, nothing is saved and the owner gets the reason. If even that fails, the message says that the markers have to be saved again. If the config is saved but the service cannot take it over completely, the message says so too.

A reading cuts its regions in another thread. It starts this step again if the config or the markers changed meanwhile, so it never mixes old and new values. Until the new config is applied it uses the marker images it already had.

The editor on the Config page still changes the numbers as they are typed. It moves no region and remembers nothing.

### D7: The page

The button *Suggest* is the first thing in the step "Lens and rotation". In the setup this is the second step, right after the camera, and the page opens it by itself. The text: "The app can calculate these values from the scale marks of the dials. Check the result, then save it."

- While it runs: button off, "Calculating". The answer is dropped if the step was closed, a slider was moved or a new reference image was loaded meanwhile.
- Afterwards the sliders carry the values, the preview is shown, and one sentence says what was found: "Calculated from 4 dials. Check that the digits are upright and level." With tilt: "The camera looks at the meter from the side, by about 5°."
- The sliders for tilt are in a closed part "Tilt, for a camera that looks from the side", which opens if a tilt is set or suggested.
- *Set to zero* and *Cancel* work for all values. Cancel restores what was saved.
- After saving: "The regions were moved along with the image. Check that they fit." or the steps with "Check". If a calibration was in use, the existing message says that the dials have to be calibrated again.

### D8: Limits of a run

- One calculation takes 0.4 s in the median and 1.1 s at most in one thread, on the server of the measurement. In a container limited to one processor of the same server it took 0.35 to 0.65 s, the first run 1.0 s. The peak memory of the process rose by about 80 MB. The health page answered within 0.15 s meanwhile. Small computers are slower; unmeasured.
- It runs in a worker thread. The previews move there too: they block the event loop today.
- `JobGuard.run` allows one at a time. During a training, a benchmark or a calibration it is refused with 409 and the text of the other pages. A reading is not touched and not waited for. Saving is not refused: it needs only the search for dials, a part of the time.
- Without a reference image: 404, "There is no reference image yet." The step is locked then anyway. If the camera cannot be reached, the stored image is used; its age is below the picture.
- With `images.process_separate`: 409, "The app fetches one image per digit and dial. They are not corrected, so there is nothing to suggest."
- A meter without dials gets the text for missing needles. The sliders work as before.

### D9: In stages

Calculation, geometry and saving, then tilt and the page. Everything is released together, so there is no version that finds a tilt but cannot correct it.

## Risks / Trade-offs

- [Only one type of meter was measured] → The limits refuse rather than guess, the preview comes before saving, and the sliders stay. README says what it was tested with.
- [Needles of another type are larger or smaller than expected] → "no needles", never a wrong value.
- [Needles and marks are not in the same plane] → Only marks are used, and they are printed on one face.
- [The centre of the lens is not the centre of the picture, for example if the camera cuts its picture] → Refused in the test with the upper half missing. A small cut is corrected a little wrong.
- [A carried box of a picture that is turned by, say, 30°] → The centre is right, the edges stay upright and may cut corners. The page asks to check them.
- [0.3 of the box size confirms a box that was drawn badly] → It was as bad before. It is carried, not improved.
- [The owner saves without looking] → The dials have confirmed the boxes, or Home says that they have to be checked.

## Migration Plan

Nothing to do for the owner. A config without the new settings gives the same pictures, readings and calibration.

Going back to an earlier version: it does not know tilt, so the picture changes and boxes and calibration no longer fit, without a message. Set the tilt to zero and save before going back. The README says so. Without tilt nothing is to be done.
