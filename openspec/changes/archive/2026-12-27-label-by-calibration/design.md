# Design

## Context

Measured with 875 archived frames of one meter (one per minute, 15 hours in October) and 32 frames of a day in December, with the current calibration, which was made from the October frames. All 907 frames could be aligned. Dial 1 is the slowest of four, dial 4 the fastest. Errors are in units of the dial itself.

"Contradiction" is the distance between the fraction of a dial and the position of the next faster one: a dial at 3.4 needs the next one at 4.0. It needs no labels, and an error of the faster dial counts only a tenth. So it is a good measure for dials 1 to 3, and none for dial 4.

## Goals / Non-Goals

**Goals:** many labelled views without work by hand; no silent mass of wrong labels; everything can be taken back.

**Non-Goals:** the best possible labels; using every archived frame.

## Decisions

### D1: One button, one background run over at most 2000 frames

A module `archive_labels.py` holds the job, `routes/archive_labels.py` the API. A run takes a copy of the config and the calibration, picks frames, and goes through them in one thread. The state (running, frames done, counts per dial, result) is in memory; what counts afterwards is on the disk. A restart ends a run, and the images saved until then stay. The same holds for *Stop*.

**At most 2000 frames, spread evenly over the archive,** as the calibration does it with 300. A constant, not a setting. Aligning a frame costs about 1 s of processor time, and the archive can hold 1440 frames a day for months. More frames of the same days add little:

| Frames, spread over the same 15 hours | 50 | 100 | 200 | 300 | 450 | 875 |
|---|---|---|---|---|---|---|
| Images kept | 60 | 67 | 83 | 89 | 100 | 118 |

(118 counts one image of dial 4 that D3 leaves out.) Slow dials need days, not frames, and the even spread gives them that.

**Readings.** Before each frame the job waits while a reading runs, and after each frame it rests as long as the frame took. Image work of a reading, median and maximum:

| | 4 cores | 1 core |
|---|---|---|
| No job | 307 / 382 ms | 468 / 531 ms |
| Job without a break | 603 / 732 ms | 1137 / 1233 ms |
| Job waits for readings | 375 / 547 ms | 857 / 1065 ms |
| **Job waits and rests** | 339 / 514 ms | 637 / 980 ms |

A reading is a few tenths of a second later, at one reading per minute. 2000 frames take about 25 minutes with 4 cores and 40 with one. A lower priority for the thread was not tried, since the threads of OpenCV would not get it.

**Refused** with a plain reason (409): a run or deletion is in progress; a training or benchmark runs or waits, because a run can delete images (D2); a calibration runs; no dial has a fitting calibration; `images.process_separate` is on; the archive is empty; less than 2 GB is free. `arrows_mode` does not matter: who reads the dials with a model can still label by the calibration. `job_guard.py` is not used, because its waiting time between two starts would only annoy after a refusal; its `JobRefused` is.

**The other way round,** training, benchmarks and the buttons that calibrate are refused during a run. One case remains: a collection that reaches its target calibrates by itself. The run waits for that, and then ends with "The dials were calibrated again in the meantime. Start again", so it never mixes two calibrations.

### D2: File names carry the mark and the calibration

`arrows/ground_truth/3.4/analog_2_20261003191331996711_label=3.47_by=calibration-20261224T142928.jpg`

- Time is that of the frame, class is cut off, and the exact value is in the name, as in `collect-many-images` D6. The filter and the training need no change for it.
- The part after `by=calibration-` is `created_at` of the calibration file in UTC. An image with another one is **outdated**. The time of the file would not survive a copy or restore, and a list beside the images would be a second truth.

| What happens | Effect |
|---|---|
| Second run, same calibration | Labelled images count as seen (`SeenImages.add_labelled`), so the same frames add nothing (measured: 0). Other frames of the grown archive add what is new. No list of used frames is kept. |
| New calibration | The images stay and are used until the next run. The page counts them as outdated. The next run deletes them as soon as the first dial of a frame can be labelled, and then adds new ones. A run that is refused, stopped before or reads nothing deletes nothing. Without the deletion, the same view could be there twice with two values. |
| *Send to labelling* on the Explore page | `_was=calibration` takes the place of the mark. Whatever a person labels then is theirs. The view still counts as seen, also while it waits, so a run does not bring the old value back. |
| Deleted on the Explore page | The next run can bring it back. The README says: correct it instead. |
| Imported as a ZIP file | The mark is removed: an upload belongs to the user. |
| *Delete these images* | All images with the mark go, outdated or not, and class folders that are empty then. |

Only files with exactly this form of name in a class folder count as marked. Links are left alone, folders as well as files, and a class folder that leads out of the training folder gets no image.

Apart from images that were sent back, only labelled ones count as seen, not waiting ones. With the collection on, waiting images show the same views, and a run would add almost nothing. *Delete duplicates of waiting images* then removes those that are labelled now.

Rejected: a folder of its own (training, statistics and Explore would all have to learn it); reading the stored images again after a new calibration (the check with the next dial needs the whole frame).

### D3: What is left out

A dial of a frame is left out if

1. it has no calibration that fits the regions (the answer has no `value`), or too little needle colour (`lacks_needle`),
2. its confidence is below `inference.confidence_threshold`, as for a reading,
3. it contradicts the next faster dial by more than 0.1, or that one cannot be read.

Rules 1 and 2 left out nothing here: lowest confidence 0.86, lowest needle share 10.7 %. Rule 3 did all the work:

| Limit | October frames left out, dials 1 / 2 / 3 | Images of dials 1 / 2 / 3 / 4 | Mean contradiction in the kept images, 1 / 2 / 3 |
|---|---|---|---|
| 0.05 | 2.5 / 31.1 / 18.4 % | 7 / 8 / 30 / 35 | 0.02 / 0.03 / 0.02 |
| **0.1** | 0.7 / 2.5 / 0.5 % | 9 / 19 / 40 / 49 | 0.04 / 0.06 / 0.04 |
| 0.2 | 0 / 1.8 / 0 % | 11 / 24 / 41 / 50 | 0.06 / 0.07 / 0.04 |
| none | 0 / 0 / 0 % | 11 / 29 / 41 / 50 | 0.06 / 0.10 / 0.04 |

With 0.1, 117 images remain, about 18 kB each. By this measure their labels are wrong by 0.04 to 0.06 on average, 95 % by less than 0.09. The offsets of the calibration were fitted to the same frames, so other days can be worse, and they are:

- **Dial 1 contradicts dial 2 in all 32 December frames, by 0.27.** Its needle had hardly moved in the frames of the calibration, so its pivot was only estimated. At another position it is wrong. Looking at two of these images confirms it. With the rule none of these is labelled; without it, every one would be wrong.
- Dial 2 is wrong by 0.2 to 0.4 in one part of its scale. The rule drops 10 of its 29 views there.
- Two calibrations from one half of the October frames each, tested on the other half: one dial contradicts in 97 to 100 % of the frames each time.

So the rule is no fine-tuning but the condition for labels that nobody looks at. If a dial contradicts in more than half of at least 20 readable frames, the page says that its calibration does not fit.

**The fastest dial** has no faster neighbour. It is left out if the next slower one contradicts it, which only shows errors above about 1 (cost: 1 image of 50). Smaller ones stay unseen:

- Chance is small: the two calibrations of the halves differ by 0.02 on average there and 0.06 at most.
- An error that every calibration makes would not show in that. An estimate through dial 3 gives a mean of about 0.2 (0.17 to 0.38 in 90 % of resampled data), but it cannot be separated well from errors of dial 3.

It is kept: it gives most of the images, its pivot is measured over the full circle, and a model reads it better with them than without (D5). The page states that it is unchecked. With a single dial, every image is unchecked.

Rejected: taking the fraction of a slow dial from the faster one. The labels would be better than the calibration (error of the neighbour divided by 10), and dial 1 would get images. But it hides a calibration that is wrong and assumes needles without play. It can be a later step.

### D4: Thinning

`SeenImages` as it is. It keeps 117 of the 3464 dial images that pass D3 (repeated with the finished module: 117, a second run 0, the December frames 7 and none of dial 1); at most 6 share a class. Hundreds of frames of a slow dial become a few. Views differ by light too, so a long archive still adds some.

### D5: Do the labels help? A check that does not use the calibration

The comparison in the proposal measured models against the calibration, which favours models trained with it. So the same results were compared again for dials 1 to 3 with a truth from the next faster dial. That dial was read once with and once without the calibration; the results differ by at most 0.02.

| Mean error, dials 1 / 2 / 3 | No own images | Labelled uncorrected | Labelled by the calibration |
|---|---|---|---|
| RepVGG A0 | 0.13 / 0.31 / 0.19 | 0.07 / 0.42 / 0.13 | **0.04 / 0.24 / 0.09** |
| HGNetV2 B0, first seed | 0.22 / 0.27 / 0.12 | 0.17 / 0.15 / 0.13 | 0.11 / 0.17 / 0.14 |
| HGNetV2 B0, second seed | 0.10 / 0.21 / 0.12 | 0.12 / 0.16 / 0.19 | 0.13 / 0.29 / 0.15 |

The gain with RepVGG A0 holds (one seed). "Calibrated labels are better than uncorrected ones" holds in 2 of 3 comparisons, not in 3. With HGNetV2 B0, own images do not help reliably. These images were not checked by D3, and the 117 images here are fewer than the 350 of the comparison.

### D6: Training and validation: no change

A stand-in for a model, which takes the value of the most similar training image of the same dial, shows how much a random split flatters:

| | Random split | Whole hours kept apart |
|---|---|---|
| All frames | 0.017 | 0.053 |
| After the filter | 0.155 | 0.194 |

Without the filter, validation would look three times better than it is; with it, 1.25 times. Splitting by hours would remove the rest, but classes with few images would get no validation image. So the split stays. What remains true: validation then measures this meter in this light, against labels of the calibration. The benchmark always used all labelled images, also those of the training; that is not new.

### D7: Changed regions, moved camera

- **Regions.** Archived frames are whole images and are cut with today's regions. The calibration has to fit these, which rule 1 checks. So all frames are usable after an edit and a new calibration, and none before it.
- **Small movements** are removed by the alignment. The December frames are shifted by 6 pixels and turned by 0.4 degrees against October; dials 2 and 3 contradict by 0.03 and 0.02 there, not more than before.
- **Large movements.** Either the frame cannot be aligned and is left out, or the angle of view changes and the calibration does not fit one side of the move. Rule 3 finds that for all dials but the fastest. No date is compared: nothing in the archive says when the camera moved.
- Broken or vanished files are skipped and counted.

### D8: What the user sees

Under *Add data* on the Training page, after *Upload a ZIP file*:

> **Label dials by the calibration**
> The app reads the calibrated dials in the archived camera images and saves every different view as a labelled image. Nobody checks these labels. A dial that contradicts the next faster one is left out. The fastest dial cannot be checked that way.
>
> [Label archived images] [Delete these images]

| State | Text |
|---|---|
| Before a run | "875 images in the archive. No dial image is labelled by the calibration yet." |
| More than 2000 | "20,000 images in the archive. A run uses 2000 of them, spread over the whole time." |
| Running | bar, "340 of 875 images", button *Stop* |
| Done or stopped | "117 dial images added", then one line per dial: "Dial 2: 19 added, 22 of 875 readings left out" |
| Calibration does not fit | "Dial 1 contradicts dial 2 in 32 of 32 images. Its calibration does not fit. Calibrate the dials again, then run this again." |
| Outdated | "117 of these have values of an earlier calibration. The next run replaces them with images from the archive." |
| No archive | "There are no archived images. Set archive_raw_images: true under alignment in the configuration and let the app read for some days." |
| Not calibrated | "The dials are not calibrated. Calibrate them first." with a link to the page |
| Training runs | "A training or benchmark is running. Try again when it is finished" |
| Ended early | "The run ended early", the reason, and how many images were added |
| Before deleting | "Delete all 117 dial images that were labelled by the calibration? Images that you labelled stay. This cannot be undone." |

## Risks / Trade-offs

- [Labels are systematically wrong and nobody looks] → D3, the message per dial, *Delete these images*. For the fastest dial only the last one helps.
- [Images are lost when a new calibration replaces them and the archive has meanwhile deleted the frames] → the page says so before the run; the old values would contradict the new ones.
- [One meter] → the limit of 0.1 and the filter were not tested on another one.

## Migration Plan

Pull the image. Nothing happens until the button is pressed. Older versions use the images as labelled ones and cannot delete them together; delete them before going back if that matters.
