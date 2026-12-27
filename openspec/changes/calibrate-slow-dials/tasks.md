# Tasks

Containers use names starting with `sd-`, ports 8005 to 8007 and their own image tag. The trial on 8002 and its data are not touched. No values of a real meter in tests, texts or commits.

## 1. Calculation (D1, D2, D3, D7)

- [x] 1.1 `calibrate_dials`: parallax samples from measured pivots, hand-set ones only without a measurement. Verify with synthetic dials (`test_arrow_calibration.py`): with a wrong hand-set centre of A2, A1 is within 0.2 on the whole scale (0.57 before); a hand-set centre as the only one still feeds the model
- [x] 1.2 Report entries `override_off_px` and `seen`. Verify the numbers for a dial seen in one arc, in two arcs and across zero; a file from before the change loads with the same readings, and `CALIBRATION_VERSION` is unchanged

## 2. Comparison before replacing (D4)

- [x] 2.1 Present calibrations as an argument; both contradictions per dial in the report; failed run if one is over 0.05 worse. Session and `POST /api/arrows/calibrate` use it. Verify: worse one leaves the file untouched and gives both numbers; not applied after setting or releasing a centre, with a moved box, without or with an unreadable file
- [x] 2.2 `scripts/calibrate_arrows.py --compare FILE`; verify that it prints both and writes nothing

## 3. Calibration page (D2, D3, D4)

- [x] 3.1 Status route and `calibration.js`: doubtful hand-set centre, where the needle was seen, comparison with the previous calibration. Verify with route tests, also for an old file; "Start collecting" does not become the main button because of a doubtful centre
- [x] 3.2 README, "Calibrating the Dials": slow dials, when to set a centre by hand, what the comparison can and cannot tell

## 4. Watching the contradictions (D5)

- [x] 4.1 `dial_fit.py`: runs, both levels, end of each. Verify: 9 and 10 readings, change of direction, across zero, repeated image, unresolved reading, new detector, stale or missing calibration, one dial only, other modes
- [x] 4.2 Note on Home through `DialDoubts`. Verify texts, order of the notes, and that status, health, warnings and MQTT are the same as without the note (`test_new_install_dials.py`)
- [x] 4.3 Health reason `dials_contradict`. Verify the order of the reasons, start and end, the message to Home Assistant, and that readings are still published (`test_health.py`, `test_health_service.py`)
- [x] 4.4 README: note, reason and upgrade note

## 5. Check of the whole

- [x] 5.1 Replay the images of the design through the finished code, outside the repo: the present calibration gives the note, the one from measured centres none; the comparison refuses the trial calibration
- [x] 5.2 Throwaway container with synthetic images: calibrate with a wrong hand-set centre, release it, look at the Calibration page and Home at 1280 and 360 px, light and dark
- [x] 5.3 Backlog entry for D6 with its numbers; this change in the order of `openspec/config.yaml`
- [x] 5.4 Unit and regression tests, ruff, `openspec validate --all --strict`
