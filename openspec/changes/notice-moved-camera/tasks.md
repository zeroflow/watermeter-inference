# Tasks

Work only in the own worktree. The instances on 8001 and 8002, their data and the image tag `watermeter-dashboard` are not touched. Containers get names starting with `cm-` and their own tag. Tests use synthetic pictures: no image, value or number of a real meter in files or commits. One pytest process at a time.

## 1. Comparison (D1)

- [x] 1.1 `feature_alignment.py`: estimate without the limits of `align()`, whose results stay the same. Verify with the present tests of the alignment
- [x] 1.2 `camera_position.py`: shift of two raw images and the three results. Verify with synthetic pictures: same picture with noise and other light, 0.2 %, 0.5 %, 1.9 %, 2.2 %, turned by 137 and 180 degrees, mirrored, other size, upright format, black, broken, too few features

## 2. State (D2, D4, D5, D6)

- [x] 2.1 `CameraPosition`: judge, answer, views in use, `since`, clean-up, checksum. Verify every row of the table in D2, both answers, coming back with and without an open question, nothing at stake, at most four images, restart in each state
- [x] 2.2 Faults: damaged, unreadable and missing file, full or read-only disk, end between state and reference, reference replaced from outside. Verify that no image is lost and no old calibration is used
- [x] 2.3 First start after the update, in the lifespan of `app.py`, in a thread. Verify with files of the present version: calibration in use stays so, turned images count as outdated, images shifted by 0.5 % stay, no reference, no images; a failure does not stop the start

## 3. Calibration and reading (D7, D8)

- [x] 3.1 `picture` in the calibration file, one check for all readers. Verify: moved, shifted, rotation, lens, changed back, file without `picture`, same readings as before for an existing file; one-shot command
- [x] 3.2 Picture noted before the alignment. Verify a new reference between alignment and recognition, in both directions
- [x] 3.3 `calibration_session.py`: view of the images, pause, end, refusal, result thrown away, centres set by hand. Verify each row of the table in D8, and that only `start` deletes
- [x] 3.4 Calibration from the archive and `scripts/calibrate_arrows.py` with `since` and `picture`; text if no image aligns. Verify both, and that no folder is named
- [x] 3.5 `archive_labels.py`: images since the move, number left out, end of a run, refusal. Verify the scenarios of the spec, also with a time zone other than UTC

## 4. Pages (D9)

- [x] 4.1 `routes/roi.py`: judge in both ways to get a reference, result in the answer; routes for state and answer. Verify order of storing, 409 for an old question, login needed, route inventory
- [x] 4.2 ROI page: question and message. Verify with the JavaScript tests, keyboard and screen reader texts, and after a reload
- [x] 4.3 Calibration page: question, reasons, main button, dropped centres. Verify the same way
- [x] 4.4 Note on Home and number on the Training page. Verify texts, order of the notes, and that status, health and MQTT are unchanged
- [x] 4.5 README: "Calibrating the Dials" (after moving the camera, after changing rotation or lens), "Labelling dials by the calibration", new routes, upgrade note

## 5. Check of the whole

- [x] 5.1 Outside the repo, with copies of the real images: the results of D1 through the finished code; update of a copy of the reported state (the 895 images count as outdated, the calibration is not used); the 8 px case with "no" and "Calibrate now" reads within 0.05 of before on average
- [x] 5.2 Throwaway container with `debug_clean.sh --image=<own tag>` and synthetic pictures: unmoved, unclear with both answers, moved, turned back, restart in between; ROI page, Calibration page and Home at 1280 and 360 px, light and dark. Remove it afterwards
- [x] 5.3 This change in the order of `openspec/config.yaml`
- [x] 5.4 Unit and regression tests, export tests separately, ruff, `openspec validate --all --strict`
