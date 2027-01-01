# Design

## Context

Everything was measured with the images of one meter, 1600 x 1200 pixels: reference images before and after the move, and samples from the archive of two days in October, four days in December and the hour after the move. 1.0 is one number on a dial.

**Shift** below means: compare two raw images by their features, and take the largest distance that any of nine points moves. The points lie at 10, 50 and 90 % of width and height. One number thus covers shift, rotation, scale and perspective. It is given in pixels and in percent of the longer side.

### What the images show

| Pair | Samples | Shift | Rotation |
|---|---|---|---|
| same position, 15 hours | 20 | 0.5 to 0.9 px (at most 0.06 %) | 0.01° |
| same position, 40 minutes after the move | 16 | 0.2 to 0.6 px | 0.02° |
| reference of October against December | 36 | 7.7 to 8.1 px (0.5 %) | 0.43° |
| two images less than two minutes apart while the camera was adjusted | 1 | 223 px (14 %) | 16° |
| before against after the move | 1 | 1510 px (94 %) | 137° |
| only the housing in the picture | 34 | cannot be compared | |

- The camera did creep by 8 px at some time in twelve weeks. Within the four days in December it stood still.
- Nothing was observed between 0.5 % and 14 %.
- The comparison survives other light: 0.4 times and 1.8 times the brightness, blur and strong JPEG compression change the result by at most 0.5 px. At 0.15 times the brightness there is no result. Reduced to 640 x 480 the same pairs give 0.04 % and 0.45 %.
- One comparison takes 0.4 s with two threads.

### What a shift does to the calibration

A calibration stores the centre of a needle in pixels of its crop. If the new reference is shifted and the boxes keep their numbers, the picture moves below the centre. This has nothing to do with parallax, and it is the larger effect. Read with the same calibration, 30 images, boxes unchanged:

| New reference | Mean change A1 / A2 / A3 / A4 | Largest change A1 to A3 |
|---|---|---|
| shifted by 2 px | 0.03 / 0.03 / 0.03 / 0.03 | 0.08 |
| shifted by 4 px | 0.06 / 0.05 / 0.06 / 0.07 | 0.13 |
| shifted by 8 px | 0.12 / 0.10 / 0.11 / 0.17 | 0.30 |
| shifted by 16 px | 0.25 / 0.20 / 0.37 / 0.60 | 4.3 |
| real image, 8 px and 0.43° | 0.10 / 0.04 / 0.02 / 0.03 | 0.12 |
| the same, calibrated again from the October images | 0.01 / 0.01 / 0.01 / 0.01 | 0.03 |

(Shifts are the worse of two directions.) The last row matters: after a small shift the old images are as good as ever, only the calculation has to be repeated.

A changed setting does the same without any new reference: a rotation of 0.5° more with unchanged boxes moves A1 by 0.09, a lens value of -0.16 by 3.5.

### What a move does to the parallax

The needles lie above the scale. In this calibration a centre moves by 0.031 px for each pixel of distance. In a pinhole model with random camera moves, the images are aligned again and the centres compared. Worst change of any dial, at a focal length of one image width:

| Shift up to | 0.045 px per px | 0.1 px per px |
|---|---|---|
| 0.25 % | 0.01 | 0.03 |
| 0.5 % | 0.02 | 0.06 |
| 1 % | 0.04 | 0.11 |
| 2 % | 0.08 | 0.17 |
| 3 % | 0.12 | 0.28 |

This part is calculated, not observed.

## Goals / Non-Goals

**Goals:** a calibration is never used for a picture it was not made for, except for a shift that hardly matters; images of days and weeks are not given up without need; an update changes no reading.

**Non-Goals:** exact limits for every camera; repairing a calibration by calculation.

## Decisions

### D1: Raw images are compared, with fixed limits

`camera_position.py` compares the raw images, before lens and rotation. These settings can then neither hide a move nor look like one. The features and the robust estimate come from `FeatureAligner`. Its `align()` is split, so that the estimate can be used without the limits for rotation, scale and perspective, which would refuse every real move. The user's `min_inliers` and `min_inlier_ratio` do not apply here, only the defaults (30 and 0.3).

| Result | Condition | Reason |
|---|---|---|
| unmoved | shift up to 0.25 % (4 px of 1600) | 4 times the largest noise (0.06 %); half of the real creep; costs 0.06 on average |
| moved | shift above 2 % (32 px) | 4 times the real creep, a seventh of the smallest real move; up to here a wrong answer of the owner costs about 0.1 through parallax |
| unclear | between, or no comparison possible | |

- A camera that turns, mirrors or resizes its own image gives "moved" or "unclear". That is right: old images no longer align.
- An error in the comparison counts as unclear and never stops the owner from getting a new reference.
- Ruled out: comparing the aligned images (depends on the settings), separate limits for rotation, scale and perspective (the points near the corners already contain them), and a comparison of the file (every image is different).

### D2: Two things are kept apart: view and position

- A **view** is one reference picture, up to the unmoved limit. A calibration and centres set by hand belong to a view, because they are in pixels.
- A **position** is a place of the camera. Collected and archived images belong to a position, because they are raw and are aligned again each time. It can have several views, if the owner says that the camera was not moved.

For every new reference image:

1. It is compared with the image of each view that is still in use: the current one, that of the collected images, that of the calibration and that of an open question.
2. If one of them is unmoved, this view is current again. Its first image stays the yardstick, so many small steps cannot add up unnoticed.
3. Otherwise it is a new view. If all comparisons say "moved", it has a new position. If one is unclear, the question is open, and until the answer the new view has a position of its own.

This answers the order of things:

| Case | Result |
|---|---|
| Several images in a row while the camera is adjusted | each is compared with the view of the calibration and the collected images; intermediate views are dropped |
| Camera turned back | the old view is current again, and calibration and images count again |
| First image dark or showing the housing, second one fine | the question closes by itself |
| Regions saved later | no effect, the check of the boxes stays as it is |
| Creep over months, a new reference each time | noticed as soon as the sum passes 0.25 % |

### D3: While it is unclear, the calibration is not used

Above 0.25 % the calibration no longer matches the picture, whether the camera was moved or not. So it is outdated at once, and the question is only about the images:

- **"Yes, it was moved"**: as if it had been noticed.
- **"No"**: the new view gets the position of the old one. The images stay usable, and the page offers "Calibrate now". The calibration does not start by itself, because the boxes may still have to be adjusted.
- **No answer**: nothing is deleted. Calibrating and labelling are refused with the question as the reason. "Start collecting" is allowed and counts as "yes".

The cost: after a shift of 8 px the dials are read without calibration for some minutes, although the calibration would have been only 0.1 off. Uncalibrated dials of this meter contradict each other by 0.2 on average. But that state is flagged, and the other is not. The alternative, to go on with the calibration until the answer, would leave 0.3 or more at 16 px.

The app asks only about a position that the calibration or the collected images belong to. Otherwise nothing depends on the answer, and "unclear" counts as moved. This is also so after a move that was noticed: a dark image then raises no question about the earlier position.

### D4: What is stored where

`/data/camera_position.json`, written only by `CameraPosition`:

| Key | Meaning |
|---|---|
| `version` | 1 |
| `reference` | SHA-256 of the reference image that was judged last |
| `view` | id of the current view |
| `views` | per id: `position` |
| `since` | since when archived images belong to the current position, or null for "all" |
| `question` | open question: the earlier view, its `since`, and whether shifted or not comparable; or null |

`/data/camera_views/<id>.jpg` is a copy of the first image of each view. Views that nothing uses are removed; at most four remain. Ids are made by the app and never come from a request.

The other files only name the view they belong to, and keep their one writer:

- `arrow_calibration.json`: `picture` with `view`, `rotation` and `fisheye`.
- `calibration_collection.json`: `view` for the collected images, and `picture` in each entry of `pending_overrides`, because a centre depends on rotation and lens too.

A missing name means the view `first`, which is the reference at the time of the update. A missing `rotation` or `fisheye` is not checked.

Order when a reference arrives: compare in memory, write the view image and the state, then replace the reference. If storing fails, the old reference stays and the owner gets the existing message. After a crash in between, the checksum does not match, and the start judges the image again. The same covers a reference that was replaced by hand or by an earlier version.

A damaged state file is put aside like other files. The views are then rebuilt from `camera_views/`, and the reference is judged against them. `since` becomes the time of the reference.

### D5: The time of the move

`since` is the time of the first reference image that shows the current position. The camera moved earlier, but images between the move and that reference belong to neither. Coming back to an earlier position also starts a new time, because the archive holds images from in between. It does not if the question was still open, or if the answer is "no".

Archive names carry the local time of the container. `since` is stored with its time zone and converted for the comparison.

### D6: What the first start after the update does

1. Without a reference image: nothing. The first one becomes the view `first`.
2. Otherwise the present reference becomes `first`, and everything stored belongs to it. So every calibration that works today goes on, whatever was done before.
3. Three collected images (first, middle, last) are compared with the reference. If every comparison that gives a result says "moved", the collected images count as outdated. This is left out while a collection is running: it goes on, and its images belong to `first`.
4. Up to nine archived images from before the reference, spread over the whole time, are compared with it. If any of them says "moved", `since` is the time of the reference. One is enough: the archive can also hold images of the housing, and the last ones before the reference can already show the present position, as they do in the install of the report. "Unclear" changes nothing here, and nothing is asked.

Steps 3 and 4 give the install of the report the right message after the update. They take 1 to 5 s once, in a thread and before the first reading. If they fail, step 2 holds.

If `/data` cannot be written, everything counts as `first`, and the log says so.

### D7: Reading

`CalibratedArrowDetector._is_stale` gets the current picture (view, rotation, lens) beside the boxes, and every reader of the file uses the same check: `dial_doubts`, `matching_dial`, `DialReader`, the status of the Calibration page. Outdated dials take the existing way: read around the centre of the box, named on Home, in the log once.

A reading can overlap with a new reference: aligned with the old image, read after the switch. So the picture is noted before and after the alignment. If it differs, or if the reference is being stored at that moment, this reading uses no calibration.

The one-shot command reads the state file and writes nothing. Without a file the view is `first`.

### D8: Collecting, calibrating and labelling when a move is noticed

| At work | Moved | Question open | Camera unmoved again |
|---|---|---|---|
| Collection | ends with the reason, images stay until the next start, no calibration | pauses, goes on after "no", ends after "yes" | goes on, if it was only paused |
| Calibration | its result is thrown away | the same | |
| Labelling the archive | ends with the reason, keeps what it saved | the same | |

- `previous` is not handed over if the present calibration is outdated. The comparison would measure it in the wrong picture and mean nothing.
- Centres set by hand are only used for their own view. They are dropped when a calibration for another view is saved, and the page says which ones. Until then they stay in the files, in case the camera returns. A centre set after the move has the new view and counts.
- The calibration from the archive (`POST /api/arrows/calibrate`) uses images since `since`. So does `scripts/calibrate_arrows.py`, if the state file is beside the reference. It also writes `picture`.
- The raw archive itself is not touched and keeps its own age limit.
- With `images.process_separate` there is no calibration, so nothing is asked. The position is still kept up to date, for a later switch to whole images.
- Images that the calibration labelled earlier stay. The next run replaces them as today, but only if it can label something.

### D9: Pages

- **ROI page**, below the camera image: the question with two buttons, or one sentence with a link to the Calibration page. The page asks for it after every new image, every saved step and a reload.
- **Calibration page**: the same question; outdated images and calibration as problems; "Start collecting" as the main button after a move, "Calibrate now" after "no". Outdated images are not "ready", and "Calibrate now" is off.
- **Home**: the existing note with another title and text. While the question is open it says that the dials are read without the calibration until it is answered and they are calibrated again.
- With dials that are read by a model or only by the needle colour, the ROI page still asks, because the archive can be labelled by the calibration. It says nothing else then.
- **Training page**: how many archived images are left out because of the move.
- `GET /api/camera-position` and `POST /api/camera-position/answer` with `moved` and the view the question was about. An answer to a question that has changed is refused with 409.

Texts:

| Case | Text |
|---|---|
| question, shifted | "Was the camera moved? The new image is shifted against the earlier one." |
| question, not comparable | "Was the camera moved? The new image could not be compared with the earlier one." |
| below the question | "The dials are read without the calibration until it is made again. Collected images can only be used for that if the camera is where it was. Your answer deletes nothing." |
| moved | "The camera was moved. The calibration and 895 collected images belong to the earlier position and are not used. Check the boxes of the dials, then collect new images." |
| after "no" | "The image has shifted a little. The calibration does not fit any more. Check the boxes of the dials, then calibrate again. The collected images can be used." |
| no image aligned | "none of the 300 images fits the reference image. They probably show an earlier camera position. Collect new images." |

## Risks / Trade-offs

- [The limits come from one camera] → Relative to the image size, checked at 640 x 480 with reduced images only. An error leads to a question or to a dial read without calibration, both visible.
- [A shift below 4 px still costs up to 0.06 on average] → Accepted; a value becomes wrong at 0.5. If it adds to another error, Home names a dial that contradicts by 0.2.
- [The owner answers "no" although the camera was moved] → Above 2 % nothing is asked. Below it the parallax costs about 0.1, and the new calibration is compared with itself as before.
- [Not comparable, and the owner answers "no" although it was moved far] → The images do not align, and the calibration says so.
- [Alignment by markers or none] → The crops then do not follow the reference image, so a calibration can be called outdated without need. It is visible and one click repairs it.
- [Archived images from between a move and the new reference] → Left out. Before the new reference is taken, a labelling run uses what aligns, as today.
- [The reading without calibration is less exact] → Same state as in every new install, and named on Home.

## Migration Plan

Nothing to do for the owner. Going back to an earlier version works: it ignores the new keys and files. Coming forward again, a calibration made in between has no `picture` and belongs to `first`. If the camera was moved since, it is outdated and has to be repeated.
