# Tasks

Work only in the own worktree. The instances on 8001 and 8002, their data and the image tag `watermeter-dashboard` are not touched. Containers get names starting with `fr-` and their own tag. Tests use drawn pictures: no image, value or number of a real meter in files or commits. One pytest process at a time. All groups are released together.

## 1. Search (D1 to D5)

- [x] 1.1 Digits in `region_search.py`. Verify with drawn meters: 3, 5 and 8 wheels, half turned last wheel, light from one side, three sizes; print with a longer number above the row; text, tiles, plain boxes and an empty picture give nothing
- [x] 1.2 Dials: second look for missing ones, fitted centre and radius, order. Verify: a needle that is partly dark, 2 to 6 dials, centre within 2 px of the drawn one, strong lens distortion, a red spot without scale, dials in a line, order taken from saved dials
- [x] 1.3 Markers and sizes of the boxes. Verify: never on a dial, a digit, a highlight, the border or a drawn leak indicator; repeated print is not chosen; no pair in a picture without print
- [x] 1.4 The finished code against the archive, outside the repo: the first table of the design, the limits and the sizes, with images of the check group; digit boxes of a few sizes in between. Correct the design if they differ

## 2. Save (D7, D9)

- [x] 2.1 `view_change.py` takes regions; `POST /api/roi/setup`. Verify: one change of the config, all three kinds, each kind left out, entries of `regions_to_check`, kept kinds carried or listed, the tests of `/api/roi/view` unchanged
- [x] 2.2 Refusals and faults. Verify: image or regions changed since the search, invalid numbers, fault at the second marker and at the config leaves every file as before, login needed, route inventory, a reading during the save
- [x] 2.3 Comparison of saved and found regions. Verify: same view, earlier position, two boxes at one dial, other number of digits, nothing saved; fewer dials than saved; collection goes on and its calibration uses the new boxes and all images, calibration outdated only with new dial boxes

## 3. Search on the server (D8, D10)

- [x] 3.1 `POST /api/roi/find-regions`. Verify: full result, every row of the table in D8 with its text, given correction, every refusal of `suggest-view`, and that the health page answers during a run
- [x] 3.2 The two previews accept a correction. Verify: same values as after saving, and unchanged without it
- [x] 3.3 README: routes

## 4. Page (D6)

- [x] 4.1 Step, search, check list and save in `static/find-regions.js`, with the choice between saved and found. Verify with JavaScript tests: nothing saved before *Save all*, no kind saved that was not in the list, *Reload image* in the step does what the other one does, fewer dials than saved, first and last digit, A1, own numbering, remove, add, draw, late answer dropped, Cancel, next step, *Set up by hand*
- [x] 4.2 Look and access. Verify: keyboard only, announcements, no inline script or style, 1280 and 360 px in light and dark
- [x] 4.3 README: setup, after moving the camera, what it was tested with

## 5. Check of the whole

- [x] 5.1 Outside the repo, with copies of real images and configs: search and save for the four views, as a first setup and with saved boxes; digits read by the service and dials calibrated as in D4
- [x] 5.2 Throwaway container with `debug_clean.sh --image=<own tag>`: first setup, second search, search after another image, refusal, restart. Duration and memory with one processor; correct D10. Remove it afterwards
- [x] 5.3 This change in the order of `openspec/config.yaml`
- [x] 5.4 Unit and regression tests, export tests separately, ruff, `openspec validate --all --strict`
