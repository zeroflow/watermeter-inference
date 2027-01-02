# Tasks

Work only in the own worktree. The instances on 8001 and 8002, their data and the image tag `watermeter-dashboard` are not touched. Containers get names starting with `nb-` and their own tag. Tests use drawn pictures: no image, value or number of a real meter in files or commits. One pytest process at a time. All groups are released together.

## 1. The rule (D1, D2, D5, D7)

- [x] 1.1 Limit from the needle in `opencv_arrows.py`, `value_min: int | None`, one helper for the colour settings of the config, used by `inference.py` and the detectors. Verify with drawn dials at brightness factors 1, 0.75 and 0.5: tip over a printed number is part of the mask; light needle gives the same mask as 50; the limit stays between 25 and 50; noise changes it by no more than 3; blue needle with set hue; empty and black crops give 50
- [x] 1.2 Set limit. Verify: masks identical to those of the present code for 0, 30, 50 and 255, in both detectors
- [x] 1.3 `lacks_needle`: largest spot if the limit adapts, all pixels otherwise, and `routes/roi.py`. Verify: light and dark face without a needle, scattered red pixels of more than 2 % in total, a dark needle is not reported as missing
- [x] 1.4 Schema without default, comment in `config.yaml`, README (`value_min`, dark pictures, needles of other colours). Comment and README say to calibrate again after `value_min` was changed or removed. Verify: config without the setting, with 50 and with an unusable value; the shipped config is valid

## 2. Calibration (D3, D4)

- [x] 2.1 `value_min` per dial in `DialCalibration`; calibration, reading, overlay and comparison of angles use the limit from the table in D3. Verify every row of the table; a file without the key gives the same values as the present code for drawn light and dark dials; save and load; `CALIBRATION_VERSION` is still 1; labelling of the archive and the one-shot command follow
- [x] 2.2 Comparison with the present calibration, each with its own limit, also in `scripts/calibrate_arrows.py`. Verify: an earlier calibration gets the contradiction of its readings
- [x] 2.3 Hint on the Calibration page. Verify: 29 % and 10 % removed, `value_min` set, dial calibrated by this version, outdated calibration, no image yet; the sequence calibrated by an earlier version with 30, updated, setting removed: nothing with the setting, hint and limit 50 after it, no hint after a new calibration; text with Python and JavaScript tests; status, health and MQTT unchanged
- [x] 2.4 README: calibrate again in a dark picture, going back to an earlier version

## 3. ROI page (D6)

- [ ] 3.1 `view_suggestion.py`: 50, then the adapting limit; `dial_centres` with the adapting one. Verify with drawn meters: same suggestion as before in a light picture, suggestion at 0.6 times the brightness, every refusal with its present text, set limit tried once, saved regions carried in a dark picture
- [ ] 3.2 `region_search.py`. Verify with drawn meters: dials at 0.6 times the brightness, dark housing and plain red spots give none

## 4. Check of the whole

- [ ] 4.1 The finished code against the archive, outside the repo, both halves as in the design, with images that were not used for it where there are enough. Correct the design if the numbers differ. Required:
  - current view: no dial worse than with fixed 30 by more than 0.002
  - October, December, 1 January: average of the three dials no worse than with fixed 50 by more than 0.002, no single dial by more than 0.01
  - calibrations made with the present code: every value identical before and after, both without `value_min` and with `value_min: 30` in the config
  - 90 images in a row at night: 95th percentile of the change no more than 0.005 above fixed 30
- [ ] 4.2 The same for the ROI page. Required: suggestions in at least as many October, December and current images as with the present code, four dials in each of them, no suggestion and no dial in any of at least 40 pictures of the housing; no crop of the housing passes for a dial with a needle
- [ ] 4.3 Duration of a reading before and after. Required: at most 10 ms more for four dials
- [ ] 4.4 Throwaway container with `debug_clean.sh --image=<own tag>`: first setup, a calibration file of the present version, hint and new calibration, restart; Calibration page at 1280 and 360 px, light and dark. Remove it afterwards
- [ ] 4.5 This change in the order of `openspec/config.yaml`
- [ ] 4.6 Unit and regression tests, export tests separately, ruff, `openspec validate --all --strict`
