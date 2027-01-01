# Design

## Context

See `proposal.md` for the motivation. All pictures show one type of meter, in four views of one camera (October, December, 1 January before and after the camera was mounted straight), and the test picture of this repo from another camera. Distances are in pixels of a picture whose longer side is 1600. R is the radius of the circle of scale marks of a dial.

### Measured

Archived images, all corrected with the values that the app suggests, compared with the owner's own boxes. These are the results of the finished code:

- **Development:** 221 images. Limits and box sizes were read off these.
- **First check:** 220 other images, drawn at random, and 50 that show only the housing. The correction refused one of the 220. In another one a dial was missing at first: its first centre was too far off for the search for further dials. That was changed, and the group then was no longer independent.
- **Second check:** 186 images that were used for nothing before, and 50 more of the housing. Nothing was changed after it.

All come from the same four views, so they show that the method is stable, not that it works for other meters.

| | Development | First check | Second check |
|---|---|---|---|
| all five digit wheels at the right place | 221 of 221 | 219 of 219 | 186 of 186 |
| all four dials at the right place | 221 of 221 | 219 of 219 | 186 of 186 |
| suggested order A1 to A4 right | 221 of 221 | 219 of 219 | 186 of 186 |
| two markers chosen | 221 of 221 | 219 of 219 | 186 of 186 |
| only the housing visible: refused | 19 of 19 | 50 of 50 | 50 of 50 |

The test picture of this repo (640 x 480, strong lens distortion, a highlight, last wheel half turned): all five wheels, four dials and two markers.

12 images of the four views, altered (with the prototype, before the last changes to dials and markers): all found at 1024, 640 and 480 pixels, with a blur of 3 px and with strong JPEG compression. At 800 pixels 11 of 12 and at 1.8 times the brightness 10 of 12 were complete, the others refused by the correction. Light from one side: all wheels, dials complete in 10 of 12. At 0.6 times the brightness, and with strong noise, the correction refuses (12 and 11 of 12). Never a wrong place.

### The first method was worse than it looked

The spike looked for a row of dark figures. On the 221 images it took a printed number for the wheels in 4, and missed the last, half turned wheel in 5. The limit for a further wheel was 0.6, with 0.59 for the largest "no" and 0.66 for the smallest "yes". It is replaced by D2.

## Goals / Non-Goals

**Goals:** the usual case needs one button, one look, at most two clicks and one save; a box is right or visibly open to correction; nothing that fits is replaced unasked.

**Non-Goals:** certainty about what the app cannot see: how many digits the owner wants to read, or the place value of a dial.

## Decisions

### D1: One pure module, in the proportions of the meter

`region_search.py`: corrected picture, needle colour and geometry in, boxes out. No file, no config, no service. It uses the dials, needles and strokes of `view_suggestion.py`.

The lens step of OpenCV stretches the picture differently in width and height if the distortion is strong: in the test picture by a factor of 1.7, in the others by less than 0.5 %. Dials are ellipses there. So the search works on a copy that is scaled to equal proportions, and the boxes are scaled back. `picture_geometry.Geometry` gets a property for the factor. The saved picture does not change.

### D2: Digits are found by their windows

Each wheel stands in a window that is darker than the face around it, whatever it shows, also half turned.

1. Brightness is divided by that of the surrounding face (closing with a square of 176 px), so light from one side does not matter.
2. At eight thresholds from 0.55 to 0.9: dark areas that fill their rectangle by at least 82 %, 30 to 220 px high, 0.35 to 1.3 times as wide.
3. The longest level row of at least three with the same size (height within 12 %, width within 20 %) and the same distance.
4. At both ends the next place is tested: the brightness has to drop across all four sides of a window there. The weakest side counts, compared with the median of the row.
5. The row is refused if any limit below is missed.

| Limit | Value | Meter | What it refuses |
|---|---|---|---|
| a further wheel, weakest side against the row | 0.32 | wheels 0.78 and more, test picture 0.45 | no wheel: up to 0.23 |
| drop at the sides, median of the row | 0.08 | 0.13 and more | faint boxes of screenshots, 0.07 |
| something darker inside each window | 0.10 | 0.31 and more | tiles and plain boxes, 0 |
| windows of this size outside the row | fewer than 3 | 0 | tiled walls, tables |
| wheels in the row | 3 to 8 | 5 | |

With these limits none of 5 drawn pages of text, 5 drawn tile patterns and a row of plain boxes gave a row, and none of 55 pictures of the housing, each in three corrections. Of 572 other pictures on the server (photos, screenshots, diagrams) one did: a pin diagram. The correction refuses it, so it could only appear in the search for digits alone.

Ruled out: the digit model as the judge. With an own model it is perfect (the field right of the last wheel was "not readable" in all 221), but a new install has only the start model, which read a digit there in all of them. The edge of the common frame: not every meter has one.

### D3: Dials

1. As for the correction: a needle with at least five marks around it.
2. Then the other spots of the needle colour are tried with what is now known: the marks stand at R and at multiples of 36°. At least six of the ten places must have a mark. This found the dial that was missing in 33 of 40 images of one view. Its marks were all visible; a part of its needle was too dark to count as one. Right ones had 8 to 10 marks, others at most 2.
3. Centre and radius are fitted to the marks at their ten angles, for the dials of step 1 before step 2 uses their size. The four radii then agree within 3 %, also in the test picture (before: 35 to 47 px there).

**Order:** clockwise, starting after the largest gap. If dials were saved before and the same number is found, their arrangement decides instead, after shift and scale are removed. Dials that stand in a line are counted from left to right. It is always a suggestion: one image does not tell the order (the spike: right in at most 15 %), and if a dial is missing, every name behind it is wrong. So the page explains A1 by the print: "A1 is the dial marked x0.1."

### D4: Sizes of the boxes

| | Size | Owner's boxes |
|---|---|---|
| digit | 1.15 x 1.10 of the window | 1.10 to 1.30 x 1.04 to 1.30 |
| dial | 2.2 R, square | 2.16 to 2.36 R |

**Digits**, read by the owner's model in 202 check images, three digits each: right 604 of 606 with the owner's boxes, 606 of 606 with the found ones; lowest confidence 0.49 and 0.99. All five wheels were right in all 221 development images. The start model reads found boxes *less* often right than the owner's: 276 against 332 of 606. It is made for collecting images only and is not a reason for another size: with larger boxes (1.3 x 1.3) it was right in only 220.

Sizes in between, on the 221 development images (663 digits). Another size would have been taken only if the own model stays as good and the start model gets clearly better. It gets worse, so 1.15 x 1.10 stays:

| Box | Own model right | Lowest confidence | Start model right |
|---|---|---|---|
| owner's | 660 | 0.51 | 372 |
| 1.15 x 1.10 | 663 | 1.00 | 295 |
| 1.20 x 1.15 | 663 | 0.99 | 264 |
| 1.25 x 1.20 | 663 | 1.00 | 276 |
| 1.20 x 1.25 | 663 | 0.99 | 285 |
| 1.25 x 1.10 | 663 | 1.00 | 282 |

**Dials**: mean contradiction between neighbouring dials, in turns; smaller is better. Two reference images per view, 40 to 60 images each:

| View | Calibrated, owner / found | By needle colour, owner / found |
|---|---|---|
| October | 0.024 / 0.024 | 0.224 / 0.167 |
| December | 0.030 / 0.031 | 0.155 / 0.222 |
| 1 January, before | 0.132 / 0.133 | 0.177 / 0.168 |
| 1 January, after | 0.077 / 0.078 | 0.065 / 0.062 |

So calibrated reading, the setting of new installs, is as good. Before a calibration it is better in one view, worse in one and equal in two: the found box is centred on the scale, the owner's in the first two views on the needle, which stands above the scale and seems shifted from the side. The calibration measures this shift; one image cannot. With 2.45 R the calibrated reading got clearly worse in six of eight runs (up to 0.32), because print outside the scale gets into the box.

### D5: Markers

Two patches of 130 x 95 px with much texture, far apart, each clearly different from every other place in the image. Left out: dials, the row of digits with one wheel distance around it, highlights, needle colour, the black border, everything further than 2.2 R outside the area of dials and digits, and large solid dark areas with their surroundings. The last one is the leak indicator: a single image cannot show that it turns, but it is the only solid dark area of that size on the face. A patch must also hold real print: between its 10 % darkest and its 10 % brightest pixels at least 0.3 of the brightness of the face. Without this rule an empty place with a few specks was chosen in one view, because it differs from all others, too. Specks of colour from the compression do not count as needle colour; they had ruled out all print of the test picture.

12 reference images with 10 others each: found again with a confidence of 0.95 to 1.00 and at most 1 px off. In all 221 development images the markers stayed at least 1.3 R from the centre of the indicator, whose radius is about 1 R. The spike had 0.87 as its lowest confidence.

They stay needed: as the only alignment with `template`, as the second one with `features`, and because the steps of the page ask for them. If no pair is good enough, none is suggested and the step "Markers" stays open.

### D6: The page

A step "Find regions" between "Camera" and "Lens and rotation". It is not part of the chain of steps that wait for each other. In the setup it opens after the camera; on an install that is set up it is closed and has the button *Start*. *Suggest* stays in the step for the correction, because tuning only the correction is a job of its own. The button is called *Find regions*, not "calibrate": that is what the Calibration page does with the needles.

**1. Start.** "The app corrects the image and looks for digits, dials and markers. Nothing is saved before you confirm." The age of the reference image, and with saved regions: "Was the camera moved? Reload the image first." The button *Reload image* stands beside this sentence and does exactly what the one above the image does, including the question about the camera. Buttons *Find regions* and *Set up by hand*, which opens the first unfinished step of today.

**2. Search.** Button off, "Looking". A late answer is dropped if the step was closed or the image reloaded.

**3. Check.** The image is shown corrected, with all boxes and names. Beside it, on a phone below it:

- "Found: 5 digits and 4 dials. Compare this with your meter."
- **Image:** *Turn by 180°*, and *Turn by 36°* if the direction is unsure. Both search again with the turned correction.
- **Digits:** one row per wheel from left to right with its picture, name and what is read in it. *Start here* makes it D1; wheels to the left are then "Not read" in the list and have a dashed box without a name in the image, and can be chosen again. *End here* does the same to the right. *Remove*. *Add on the left* and *Add on the right* put a box at the next place of the row, *Draw a digit* draws one.
- **Dials:** "A1 is the dial marked x0.1." One row per dial with picture, name, place value, value. *This is A1* turns the names around. *Number them myself*: select the dials one after the other, in the image or the list. *Remove*, *Draw a dial*; a drawn dial takes its place in the order by its position.
- **Markers:** M1 and M2 with their pictures, *Draw M1*, *Draw M2*.
- *Save all*, *Cancel*.

Choosing in the image and in the list does the same, so everything works with the keyboard. Each change of names is announced once, for example "D1 is now the third digit". At 360 px a row has the picture and name in its first line and the buttons in the second. Single pixels are moved in the steps afterwards, with the buttons that exist.

**Which digits are suggested.** At the first setup all of them, six at most, as the page allows today, counted from the right. Later as many as were saved, ending at the last wheel, unless the saved boxes fit: then the same wheels. Leading zeros do no harm, so "all" is the safe start.

*Save all* stores a kind only if its boxes, or the choice to keep the saved ones, were shown in this list. A kind that the page did not show is sent as null.

**4. After saving.** All four steps are done, and the next open one follows, which is MQTT in the setup. If dials were saved: the existing message that they have to be calibrated. If the number of digits changed: "The number of digits changed. Enter the value of your meter on Home."

Ruled out: to fill the existing steps one after the other. That would be four saves, with readings in between that use half of them.

### D7: Saved regions are kept if they fit

Found and saved boxes are compared before anything is offered. A kind fits if every saved box has a found one of its own within 0.3 of its size (dials) or of the wheel distance (digits). Measured for the owner's boxes: at most 0.15 and 0.23. Boxes of an earlier camera position were 0.6 and more off (`suggest-view`). Markers fit if the dials do.

Each kind then has the choice *Keep mine* or *Use the found ones*:

- It fits: *Keep mine* is chosen. "Your dials fit the image." If the correction changes, they are carried along as today. If nothing would change at all, the page says so and *Save all* is off. A new calculation from another image always differs a little, and each changed correction makes the calibration outdated. So if every kind is kept, a correction within 0.5° of rotation, 0.03 of lens and 1° of tilt counts as unchanged.
- It does not fit, or has to be checked: the found ones are chosen. "Your dials do not fit this image. They were set for another one."
- Nothing found of this kind: the saved ones stay, and the existing rule applies, so they may have to be checked. "No digits found. Your boxes stay as they are."

- Fewer dials found than saved: *Keep mine* is chosen, also if they do not fit, and no name changes by itself. "3 dials found, 4 are saved." With a dial missing, every name behind it would be wrong.

The saved boxes are drawn thin and dashed beside the chosen ones. Above *Save all* the page says "After saving, the dials have to be calibrated again" whenever this is so: with new dial boxes and with a changed correction.

### D8: Partial results

| Found | What the page does |
|---|---|
| dials and digits, no markers | Shows both. "No good markers found. Draw them in the step Markers." |
| dials only | "No digits found. They have to stand in windows of their own. Draw them." *Draw a digit* is there |
| fewer dials than were saved | Both numbers, and *Keep mine* is chosen (D7) |
| fewer dials than the meter has, nothing saved | The app cannot know this. It states the number, asks to compare and has *Draw a dial* |
| digits only, because the correction was refused | The reason of the refusal, then: "The digits were looked for in the image as it is corrected now." The correction is not changed by saving |
| nothing | Both reasons and *Set up by hand* |

*Save all* saves what is there. Steps without regions stay open, so the setup cannot look complete. Before a save with open steps the button reads *Save these* instead.

### D9: One save

`POST /api/roi/setup`: correction or null, and for each kind a list or null. Null means "not part of this", never "delete". `view_change.change_view` gets the regions as an argument; `/api/roi/view` is the case without any.

- Everything is checked before the config is locked: numbers finite and inside the image, at least 1 % wide, 1 to 6 digits and dials, exactly 2 markers.
- Inside one change of the config: new correction, new regions with their counts, marker images cut from the reference image, and the given kinds removed from `regions_to_check`. Kinds that were not given follow the rule of today: carried if the dials confirm it, otherwise kept and listed.
- The answer of the search carries a mark of the reference image and of the saved regions. If either changed until the save, it is refused with 409: "The image or the regions changed meanwhile. Search again." Nothing was changed then.
- If a marker image or the config cannot be stored, everything is put back, with the code that exists. The reading in another thread uses either all old or all new values, as in `suggest-view`.
- The pictures of digits and dials in `/data`, which the old routes also write, are only previews. They are written after the save, and a fault there is only logged.

**Calibration:** new dial boxes make it outdated by the rule that exists. A running *collection* goes on: its images are raw, and the camera position does not change, because the reference image does not. During a running *calculation* of the calibration the search is refused, as for *Suggest*; a save meanwhile makes that run fail with its existing message if the correction changed. An open question whether the camera was moved stays open and is shown above the steps as today.

### D10: The search as a job

`POST /api/roi/find-regions`: the rotation shown now, or a whole correction for the two turn buttons. It shares the guard and the refusals of *Suggest* (`VIEW_SUGGESTION`): one at a time, not during training, benchmark or calibration, 404 without a reference image, 409 with separate images. It runs in a worker thread.

Time of the finished code over 186 images of 1600 x 1200, median and maximum: correction 0.4 and 1.3 s, digits, dials and markers together 0.8 and 1.3 s. In a container limited to one processor of this server a search took 1.1 to 1.3 s. The container held 790 MB at most after the first search there and 929 MB after the third; a part of this is the models that read the boxes. Small computers are unmeasured.

The values in the list come from the two existing previews, which accept the correction that is not saved yet.

### Checked with real images and the finished routes

One reference image of each of the four views, outside the repo: the owner's boxes of the same view were suggested to be kept (all kinds), those of another view to be replaced, with the same three wheels. After a first setup by the search, 53 other images were all aligned by the found markers, and the owner's model read 159 of 159 digits right. Calibrated contradiction of the dials, owner / found: 0.030 / 0.023, 0.025 / 0.030, 0.116 / 0.121 and 0.079 / 0.078.

## Risks / Trade-offs

- [One type of meter] → Refusal instead of guessing, everything is shown before saving, every box can be changed, and the manual way is one click away. README says what it was tested with.
- [A meter whose digits share one long window] → "No digits found", they are drawn. Supporting it needs pictures of such a meter.
- [Wrong order of the dials gives a plausible but wrong value] → The page names the print "x0.1" and shows the place value beside each dial. It was right in every image, but of one type.
- [The owner does not notice a missing dial] → The number is the first sentence. With a missing dial the value is less precise or, if it is the first one, wrong.
- [A leak indicator of another shape becomes a marker] → With `features` a marker is only the second way. With `template` its confidence falls and the reading is refused, not wrong.
- [Found boxes read worse before a calibration, if the camera looks from the side] → Home already says that uncalibrated dials are less exact.
- [Start model reads the found boxes a little worse] → It is only for collecting, and the page ranks nothing by it.

## Migration Plan

Nothing to do. Saved regions stay as they are until the owner uses the search and saves. Going back to an earlier version works: the config has the same keys as after drawing by hand.
