# Design

## Context

Measured with 875 archived frames of one meter, one per minute for 15 hours: 3500 dial crops and 2625 digit crops, dial values from the calibration. No two crops have the same bytes. "Repeat" is a dial crop within 0.01 of a kept one, "different" one that is at least 0.05 away from every image kept until then.

| Rule | Dials kept | Digits kept | 0.1 positions of 121 | Repeats dropped | Different dropped | Per day |
|---|---|---|---|---|---|---|
| No filter | 3500 | 2625 | 121 | 0 % | 0 of 108 | 120 MB, 10,000 images |
| Today | 26 | 23 | 25 | 100 % | 2882 of 2908 | 0.9 MB |
| Today without the limit per class | 26 | 47 | 25 | 100 % | 2882 of 2908 | 1.1 MB |
| **New rule** | 132 | 6 | 107 | 100 % | 0 of 116 | 4.0 MB |

The new rule misses 14 of the 121 positions by name only: for each, an image less than 0.05 away is kept, on the other side of the step.

The last row comes from the finished module, fed reading by reading. The other rows, and the tests with noise and other limits below, come from a simulation; for the new rule it gave 127 dials, because it did not round the readings to two decimals. After a restart, the same frames add no image, and the button deletes none.

The hash is the fault, not only what it is compared with. Restricted to the same dial and the same 0.1 position, it still fails:

| Same dial and position | Dials kept | Repeats dropped | Different dropped |
|---|---|---|---|
| Hash, at most 2 bits | 1630 | 56 % | 3 of 13 |
| Hash, at most 4 bits | 633 | 85 % | 15 of 22 |
| Hash, at most 6 bits | 279 | 96 % | 78 of 86 |
| Hash, at most 10 bits | 134 | 100 % | 531 of 534 |

## Goals / Non-Goals

**Goals:** many different images, few equal ones; one rule in all places; no edit of an existing config.

**Non-Goals:** choosing the best images for training; a filter that the user has to tune.

## Decisions

### D1: The filter compares a small picture and the reading

Each image becomes 16 x 16 grey values with the same mean and contrast (deviation 40). Two images look the same if these differ by at most 3 on average. The comparison is made only within one digit or dial, and only with images of the same reading: the same digit class, or dial values less than 0.05 apart on the circle. Where one side has no exact dial value, the class cut off to 0.1 decides.

- **Limit and size.** A digit that moved by 5 % of the image height differs by at least 10.4, by 2 % by at least 3.8. With 32 x 32 values and a limit of 2, slight noise (deviation 3 of 255) already makes every digit image "different"; with 16 x 16 and 3 the rule holds up to a deviation of 6 (128 dials, 10 digits kept). At 10 it keeps most digit images. That is the harmless direction, and D4 bounds it.
- **Why the reading too.** Pictures alone keep 71 dial images and 67 positions: a small step of the needle changes little of the picture. The reading alone would drop changes of light and rolling digits.
- **Digits.** Among 478 labelled digit images with a known position, the picture never confuses two numbers. 14 images come below the limit to one of another class, each time a number and `NAN`; the class keeps both.
- **Unknown reading.** File names of uncertain images carry none. Digits are then compared by the picture alone. Dials are not compared, because that would lose positions.
- **Discrete dial models** give only a class. With steps of 1 the rule keeps 81 images and 77 positions, still three times as many as today.
- **Rejected:** no filter (10,000 images a day that nobody can label), a time limit per class (drops rolling digits), a setting for the limit (its unit means nothing to a user).

A change of brightness alone does not count as different, because contrast is normalised. New shadows do.

### D2: One index in memory

A new module `image_filter.py` replaces `image_hash.py`. `TrainingImages` owns one index for the collection and the uncertain images. A thread of its own fills it at the first reading, with the small pictures of `input/` and `ground_truth/` (0.26 ms each). The image work of a reading comes after publishing, but the next reading waits for it. So it waits at most one second for that thread. Until the index is complete, nothing is collected, and uncertain images are saved without comparing. Files that are strange, broken or gone are left out. Labelling and deleting do not touch the index; a lock protects it. An entry stays when its file is labelled or deleted, otherwise the same view would return a minute later. After a restart, deleted images are forgotten.

Position and reading come from the name: `<position>_<time>[_label=<reading>]`. Without a reading in the name, the class folder counts. Files with other names, such as uploads, are never compared with new images.

| Images in the folder | Today per reading (7 positions) | Next image on the Label page |
|---|---|---|
| 1,000 | 52 ms | 2 ms |
| 5,000 | 262 ms | 11 ms |
| 20,000 | 1047 ms | 55 ms |

With the new index, saving the images of a reading took 1.5 ms (median) and at most 5 ms in the measurement. With 20,000 pictures in it, seven comparisons take less than 0.2 s (test). The Label page needs no change for thousands of images. It shows digits first, and these are few now.

### D3: The same rule everywhere, and no clean-up at the start

| Place | Same fault today | Change |
|---|---|---|
| `low_confidence_capture.py` | yes, also against every labelled class | shared index; `dedup_enabled` and `dedup_scope` stay |
| Clean-up at the start (`app.py`) | yes; keeps 19 of the 138 images of the new collection | removed |
| Button on the Training page | yes; also blocks the app while it runs | same rule, in a thread |
| Pruning of labelled images | yes, chains of similar hashes within a class | same picture in the same class, in a thread; the first image stays; median protection stays |

The clean-up is removed, not corrected: duplicates are no longer saved, and deleting without being asked is what lost images. The pruning compares within a class regardless of the position, since uploads have none, and shows a preview as today.

With `dedup_scope: input`, labelled images are left out when the index is filled.

### D4: Free space instead of a count

Before collecting, one look at the free space of the training folder. Below 2 GB nothing is collected; the check runs at every reading, so it recovers by itself. At 4 MB a day the floor is a safety net for noisy cameras, `dedup_enabled: false`, and disks filled by others.

- A constant, not a setting. Uncertain images are exempt: they are limited to one per hour and position, and small systems that save them today would lose them.
- A file system that reports a size of 0 counts as unknown, and collecting goes on.
- The message uses the existing place on the Label page, with its own text: "The collection is paused: less than 2 GB is free. Readings go on, and uncertain images are still saved."

The counters are removed with the limit. `collection_counts.json` is neither read nor deleted, so going back to an older version works.

### D5: Old settings

- `quota_per_class` and both `dedup_threshold`: any value is valid and ignored. Schema description "No longer used". They leave the shipped `config.yaml` and `DATA_COLLECTION` in `config_check.py`.
- `data_collection.dedup_enabled`: default true, as today. `enabled`: default false, as today.
- No new setting.

### D6: Exact value in the name, class cut off

Rounding the class would be wrong for classification: 2.97 would become 3.0 and train "3", while the reading rules expect a class to cover the range from its value upwards. So the name carries the reading with two decimals, and three places use it:

- `/api/label/next-image` cuts the suggestion to 3.4. The page takes only one decimal and would show nothing for 3.47.
- `RegressionArrowDataset` and the regression benchmark use the exact value if it cuts off to the class folder, otherwise the folder. One helper for both.
- `stratified_split_regression` groups by class folder. By exact value, most groups would have one image, and all would go to training.

Regression models report one decimal, already rounded, and discrete models a class. Neither counts as exact, so the name stays as today.

Found on the way: `_create_arrow_dataset` cut 2.9 off to 2.8 with a step of 0.1, because 2.9 / 0.1 is a little less than 29. That moved 33 of 100 classes one step down (16 with a step of 0.2, none with 0.5 and 1.0), and the benchmark judged such models by other classes than those they were trained with. Corrected here, because exact names would not help such a model. Images collected before keep their value, which is 0.05 too low on average.

### D7: Labelling by the calibration is a change of its own

It puts images nobody has seen into the training data, needs a page or button and an undo for all of them, and rests on D1 and D6. Sketch for BL-150:

- **Start:** a button on the Training page, active with calibrated dials. It works through the raw archive in the background like the calibration job. The 875 frames took about 3 minutes with 6 processes, including the digits, which are not needed.
- **Simpler first step:** a collected dial image already carries the calibrated reading. "Accept all calibrated readings" on the waiting images would need neither the archive nor its 160 MB a day.
- **Mark:** `_by=calibration` in the name, so that these images can be counted and removed together.
- **Left out:** dials without a fitting calibration, too little needle colour, low confidence, and dials that contradict the next faster one by more than 0.1. In the test that was 0.8 %, 2.5 % and 0.5 % of the readings of the three dials that have a faster one. The fastest dial has no such check.
- **Thinning:** the filter of D1 leaves 132 of 3500.

## Risks / Trade-offs

- [One meter, one camera, 15 hours] → noise was added to test the limit; a noisier camera keeps more, never less.
- [The archive shows no digit rolling over] → rolling was simulated by moving real crops. The spec has a scenario for it.
- [Few digit images: 6 in 15 hours] → the digits hardly changed. Equal copies would not help training.
- [A wrong reading could hide a new view] → only if an image with that same reading also looks the same.
- [A user empties `input/` to start again] → the index remembers until the restart. The README says so.

## Migration Plan

Pull the image. Nothing is converted. Older versions still read the config and the images; a name with `3.47` shows no suggestion there. Their clean-up at the start would delete most collected images, so the README says what to switch off before a downgrade.
