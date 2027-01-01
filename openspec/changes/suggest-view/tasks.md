# Tasks

Work only in the own worktree. The instances on 8001 and 8002, their data and the image tag `watermeter-dashboard` are not touched. Containers get names starting with `sv-` and their own tag. Tests use drawn pictures: no image, value or number of a real meter in files or commits. One pytest process at a time. Groups 1 to 3 work without tilt and can be released alone.

## 1. Calculation (D1, D2)

- [ ] 1.1 `view_suggestion.py`: needles, marks, fit, angle from the lines, limits with their reasons; `scipy` in `requirements.txt`. Verify with drawn meters of known lens, rotation and tilt: found within 0.2°, 0.02 and 1°; ten rotations; four sizes; upright format; black and smeared border; two and three dials
- [ ] 1.2 What must fail. Verify each row of the table in D2 with drawn pictures: empty, dark, one dial, other needle colour (and solved with that colour set), 8, 12 and 20 marks, marks out of place, half a picture; no lines gives "unsure"
- [ ] 1.3 The finished code against the archive, outside the repo. Verify the numbers of the first table in the design, and correct the table if they differ

## 2. One geometry and one save (D4 without tilt, D6)

- [ ] 2.1 `picture_geometry.py`: `View`, `correct`, the way of a point there and back; pipeline, reference and previews use it. Verify that the pictures are identical to those of the present functions for six settings, and that a drawn dot lands within 0.1 px of the calculated point
- [ ] 2.2 Carrying of boxes and the check with the dials. Verify: same view, turn by 90 and 180 degrees, boxes of another camera position, two boxes at one dial, no dials, nothing saved
- [ ] 2.3 `POST /api/roi/view`, the four old routes through the same function, marker images, `regions_to_check` with its schema. Verify: one change of the config, numbers kept in the second case, entry removed by saving and deleting, fault while storing a marker, reference replaced meanwhile, login needed, route inventory
- [ ] 2.4 Note on Home. Verify text and link, and that status, health and MQTT are unchanged

## 3. Suggestion on the ROI page (D3, D7, D8, D9)

- [ ] 3.1 `POST /api/roi/suggest-view`, previews in a thread. Verify: the nearer of two angles, needle colour from the config, every refusal with its text and status, second run, run during a training and a calibration, and that the health endpoint answers during a run
- [ ] 3.2 Page: button, texts, turning by 180 and 36 degrees, one save, "Check" after a reload, message about carried regions. Verify with JavaScript tests: nothing saved before *Save correction*, late answer dropped, Cancel, keyboard and screen reader texts
- [ ] 3.3 README: setup, what is needed for a suggestion and what it was tested with, regions after a correction, new routes

## 4. Tilt (D4, D5)

- [ ] 4.1 Tilt in `picture_geometry.py`, settings with schema and check, comment in `config.yaml`. Verify: absent and 0 give identical pictures, dot test with tilt, no corner cut off, limits, text and infinity as value; reading, calibration, archive labels and one-shot command use it
- [ ] 4.2 `Picture` with tilt, texts of all pages. Verify: calibration file without the keys stays valid, outdated after a change, valid again when changed back; the same for centres set by hand and the cache of the aligner
- [ ] 4.3 Suggestion and page with tilt from 2° on, sliders, boxes carried with tilt. Verify with drawn pictures of 0, 1.5, 2.5 and 6 degrees, and the JavaScript tests
- [ ] 4.4 README: tilt, calibration after a change, going back to an earlier version

## 5. Check of the whole

- [ ] 5.1 Outside the repo, with copies of real images and configs: suggestion and saving for the four views; boxes carried for the own view and kept for the others; digits read as before
- [ ] 5.2 Throwaway container with `debug_clean.sh --image=<own tag>`: first setup with *Suggest*, second suggestion with saved regions, refusal, restart; ROI page and Home at 1280 and 360 px, light and dark. Remove it afterwards
- [ ] 5.3 Duration and memory of a run in this container with one processor. Correct D8 if needed
- [ ] 5.4 This change in the order of `openspec/config.yaml`
- [ ] 5.5 Unit and regression tests, export tests separately, ruff, `openspec validate --all --strict`
