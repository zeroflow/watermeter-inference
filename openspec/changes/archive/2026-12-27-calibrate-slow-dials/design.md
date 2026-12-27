# Design

## Context

Units: 1.0 is one number on the dial. The *contradiction* of a dial is its reading minus what the next faster dial demands. `calculate_total` rounds it away up to 0.5; beyond that the digit is wrong.

Data: 875 images of two days in October (calibration) and 46 images of a later day, on which the slowest dial A1 stood about a third of a turn away (test). Synthetic dials have a known truth.

### The cause

It is not the small movement itself. A1 moved less than a tenth of a turn in October, so its centre is calculated from the other dials. One of these, A2, had a centre set by hand:

| | A2 centre off the measured one | A1 centre | A1 in October | A1 on the later day |
|---|---|---|---|---|
| present calibration | 16 px | 16 px off | -0.003 | **-0.273** |
| same October images, A2 measured | 0 | measured from A2, A3, A4 | -0.010 | **+0.006** |

- The present calibration can be reproduced exactly from the October images with that hand-set centre. Leaving it out is the only difference in the second row.
- The offset hides the error where the needle was seen, and only there. Calculated over the whole dial, A1 is off by up to -0.54 (calculated -0.28 where -0.27 was observed) and A2 by up to +0.44.
- A2 had turned enough to be measured. The measured centre differs by at most 0.07 between 133 arcs of A2, A3 and A4; the hand-set one is 0.21 off.
- A trial calibration from mixed images looked bad for the same reason. A1 was measured well there. But A2 needed an offset of 0.214, which is above the limit of 0.2 and was dropped, so A2 contradicted by 0.22.
- Synthetic dials show the same: with a hand-set centre of A2 that is off, A1 is right at the seen arc (0.02) and wrong by up to 0.57 elsewhere. Without it, 0.07 at most.

## Goals / Non-Goals

**Goals:** a dial that hardly turned is read right on the whole scale; a calibration that does not fit is noticed before the value is wrong.

**Non-Goals:** a new way to estimate centres; persistent statistics about contradictions.

## Decisions

### D1: Only measured centres feed the parallax model

`calibrate_dials` keeps the measured pivot beside the one set by hand. The samples for the parallax model are the dials with a measured pivot (condition up to 20). A hand-set pivot is a sample only if its own dial was not measured. For its own dial it still wins, because the owner asked for it.

Other estimates were tested on A2 and A3: calibrate on the images of one arc, test on the rest of the dial. Error in units, 0.8 wide arcs / 2.0 wide arcs:

| Estimate | A2 mean | A2 worst | A3 mean | A3 worst |
|---|---|---|---|---|
| scale centre | 0.17 / 0.17 | 0.36 / 0.36 | 0.22 / 0.22 | 1.04 / 1.05 |
| parallax from measured dials (present method) | 0.03 / 0.03 | 0.08 / 0.08 | 0.09 / 0.10 | 0.21 / 0.22 |
| needle axes only | 0.05 / 0.04 | 0.19 / 0.15 | 0.05 / 0.04 | 0.24 / 0.16 |
| needle axes pulled to the parallax | 0.04 / 0.03 | 0.11 / 0.10 | 0.05 / 0.05 | 0.18 / 0.16 |
| centre and offset fitted to the next dial, pulled to the parallax | 0.03 / 0.03 | 0.07 / 0.08 | 0.08 / 0.08 | 0.18 / 0.18 |

No other estimate is better on both dials by an amount that matters. All stay far below 0.5, so the method stays. (Pull: 6 px for the axes, 6 px and 0.2 for the fit. Other strengths give the same picture.)

**How far it can be trusted** where the needle has never been: about 0.1 typically, 0.22 in the worst case of this test. For A1 two independent calibrations (October only, and October with the later day) differ by at most 0.11 over the whole dial. This is one meter.

### D2: A hand-set centre that contradicts the measurement is named

If the hand-set centre of a measured dial is more than 0.1 units away from the measurement (distance divided by the mean radius of the scale), the report gets the distance as `override_off_px`, and the page lists: "The centre of A2 set by hand is 16 pixels beside the measured one. Select “Use automatic centre” there unless you are sure." 0.1 lies between the largest spread of measured centres (0.07) and the real case (0.21).

Ignoring the hand-set centre was ruled out: the measurement can be fooled, for example by print in the colour of the needle, and then it is the way out.

### D3: The page says where a dial was seen

Today the page only says "Centre calculated from the other dials". The condition number is in the report, but nobody sees it. The report gets `seen`: the numbers 0 to 9 at which at least 1 % of the images, and at least 3, show the needle. For a calculated centre the card says: "Centre calculated from the other dials. The needle was only seen near 4 and 5. Elsewhere it can be read up to about 0.2 off. Home tells you if that becomes too much."

It is no problem and asks for nothing. A day of normal use turns the slowest dial by a part of a turn only, so this is the normal result of the default of 24 hours. Asking for longer would hold up everybody for a gain of at most 0.1. Without `seen` (older report) the sentence stays as it is today.

### D4: The present calibration stays if the new one fits clearly worse

`calibrate_from_archive` and `calibrate_dials` get the present calibrations as an optional argument and measure them on the same images. The report gets the mean contradiction of each dial for both. If any dial contradicts by more than 0.05 more than before, and by 0.1 or more at all, the run ends as failed: "The last calibration failed: it fits worse than the present one, which stays. A2 contradicts the next dial by 0.22 on average, with the present calibration by 0.03." The second limit keeps a good calibration (0.06 at most) from being refused. The trial calibration above would have been stopped by this (0.031 before, 0.219 after).

- It does not apply after setting or releasing a centre, because the owner decided that, nor if a box was moved or no calibration exists. The message names this way out: "Use automatic centre" if the centre was set by hand, otherwise setting it. The page offers "Use automatic centre" also for a centre that is only remembered. So nobody is stuck with a bad calibration.
- A present calibration that is wrong elsewhere but looks good in these images does not block a good new one: that one looks good as well.
- The page shows "The dials contradict each other by 0.023 on average, 0.034 with the calibration before, in the same images" in place of today's comparison without calibration, if there is a previous one.
- `scripts/calibrate_arrows.py --compare FILE` prints the same without writing anything. It calculates every centre itself and does not use centres set by hand.

The limit of this check: the new calibration is tested on its own images, so it looks a little better than it is, and nothing is known about parts of the scale that they do not show. A calibration that is good there and bad elsewhere passes, exactly like the present one did. D1 prevents the known cause, D5 finds the rest.

### D5: The running service watches the contradictions

A new module `dial_fit.py` keeps for every dial but the finest a run of readings in a row that contradict. It is fed from the arrows of `calculate_total` in the calibrated mode, for dials whose calibration is in use, and once per camera image. It is kept in memory and starts again when a calibration or the model is loaded.

| Level | Condition | Effect |
|---|---|---|
| note | 10 readings in a row at 0.2 or more in the same direction | note on Home until the next calibration or restart |
| problem | 10 readings in a row at 0.35 or more, in any direction: near 0.5 it changes with every reading | health problem `dials_contradict`, until 10 readings in a row are below 0.35 |

Measured, longest run at each limit:

| Calibration | 0.15 | 0.2 | 0.35 |
|---|---|---|---|
| present, October, A2 | 17 | 16 | 2 |
| present, later day, A1 | 46 of 46 | 46 of 46 | 0 |
| from measured centres, all 921 images, all dials | 0 | 0 | 0 |
| from mixed images, measured centres, worst dial | 12 | 0 | 0 |

So 0.2 has found every bad calibration, A2 already on the first day, without a false alarm; 0.15 would have alarmed wrongly. Single readings go up to 0.13 with a good calibration.

In a simulation with the error curve of the present calibration, the note comes at once and the problem about 0.1 m³ before the first wrong value, at up to 2 litres per reading. With 10 litres per reading without any pause the problem and the first wrong value come together, and with 30 litres neither level is reached in time. A household has pauses, and the needles then stand still for ten readings.

- **Home.** `DialDoubts` gets the dials that do not fit, and the existing note below the status shows them: "The calibration of A1 does not fit. A1 is read 0.27 lower than A2 demands. A difference of 0.5 makes the value wrong by 0.1 m³." The link says "Calibrate the dials again". At the second level the status itself says it. The order of the notes is: needle not found, not calibrated, does not fit.
- **Why no warning at the first level.** A warning would be sent with every reading and ask for a confirmation each time where confirmations are on, and the status would say "needs a look" for days while the value is right.
- **Home Assistant.** The problem sensor turns on at the second level with reason and text, as for every health problem. The first level is not sent.
- **Text of the problem.** "A1 has contradicted A2 by 0.41 in the last 10 readings, so the value can be wrong by 0.1 m³." Hint: "Compare the value with the meter and correct it if it is wrong. Then calibrate the dials again on the Calibration page." It ranks after everything that stops readings and before the value that is not stored.
- **Per reading**, `dials_mismatch` above 0.35 stays as it is.

Persisting the runs was not chosen: after a restart ten readings bring back what still holds.

### D6: `calculate_total` stays as it is

It could do better. If a dial contradicts by 0.35 or more, two digits are possible, and the one closer to the last value could be taken. Simulated over 1.25 m³ with the error curve of the present calibration and the real plausibility check:

| | accepted, but wrong | not accepted |
|---|---|---|
| today, 0.5 litres per reading | 22.7 % | 1.1 % |
| closer to the last value | 0 % | 0 % |
| today, 10 litres per reading | 8.8 % | 14.4 % |
| closer to the last value | 0 % | 0 % |
| today, 0.09 m³ used during a gap of 3 h | 15.7 % | 3.8 % |
| closer to the last value | 7.1 % | 0.9 % |

This is a clear gain, but only while a calibration is wrong by 0.35 or more. With measured centres the largest contradiction was 0.13, so it would never act. After a gap it guesses, and a wrong last value could hold itself in this range. It would also need its own rules for gaps, like those for the whole number. The gain does not justify that beside D1 and D5. It goes into the backlog with these numbers.

### D7: Files

`DialCalibration` is unchanged, so `CALIBRATION_VERSION` stays 1. `seen`, `override_off_px` and the comparison are optional entries of the report. An older image reads a new file.

## Risks / Trade-offs

- [A meter whose dials contradict by more than 0.2 for mechanical reasons keeps the note after a new calibration] → an offset up to 0.2 is corrected; the note changes no reading. Not seen on the one meter measured.
- [Dirt or a reflection for ten readings leaves the note until a restart] → the note asks for a calibration, which does no harm. A note that comes and goes with the position of the needle would be worse.
- [An error above 0.65 looks like one below 0.35 in the other direction] → on the way there the dial passes both limits, and the note stays.
- [Few readings a day] → ten readings then take days. The status still names every single contradiction above 0.35.
- [All numbers come from one meter] → the limits are constants in one place.

## Migration Plan

Nothing to do on an update. An owner whose calibration does not fit gets the note after ten readings. Rolling back needs no step.
