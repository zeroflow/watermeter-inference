# Proposal

## Why

On one real meter the slowest dial is read 0.27 too low, although its calibration looked good (contradiction 0.03 on its own images). Further round the dial the error passes 0.5, and then the value is silently wrong by 0.1 m³. The cause is a centre that was set by hand for the second dial, 16 px beside the measured one. The app trusts such a centre fully and calculates the centre of the slowest dial from it.

## What Changes

- The centre of a dial that hardly turned is calculated only from measured centres. A centre set by hand counts for its own dial, and for the others only if nothing better was measured.
- The Calibration page says when a centre set by hand does not match the measured one, and which button solves it.
- The Calibration page says where on the scale a dial was seen if its centre was calculated, and that it can be less exact elsewhere.
- Every calibration is compared with the present one on the same images. If the new one fits clearly worse, the present one stays and the page says why.
- The running service notices a dial that keeps contradicting the next one: a note on Home from 0.2 on, and a health problem, also in Home Assistant, from 0.35 on. The value becomes wrong at 0.5.

## Capabilities

### New Capabilities

- `dial-calibration`: how the centres of the needles are found, what the owner learns about their quality, and when a new calibration replaces the present one.

### Modified Capabilities

- `home-reading`: a note while the calibration of a dial does not fit.
- `reading-health`: a lasting strong contradiction is a problem.

## Impact

- `arrow_calibration.py`, `calibration_session.py`, `routes/calibration.py`, `calibration.js`, `scripts/calibrate_arrows.py`; a small new module `dial_fit.py`; `position_utils.py` (`DialDoubts`), `calibrated_arrows.py`, `watermeter_service.py`, `reading_view.py`, `health.py`; README.
- The calibration file keeps its shape and its version. Existing files are read as before. Only the free-form report gets more entries.
- No new setting. No reading changes until the owner calibrates again.
- Existing installs whose calibration does not fit get the note after the update, and possibly the problem sensor. That is intended and goes into the upgrade notes.

## Assumptions

- A centre set by hand enters the calculation for other dials as if it was measured: `calibrate_dials`, "a manual pivot is as good as a measured one".
- An offset above 0.2 is dropped without a message: `fit_offsets`; reproduced with real images and with synthetic dials.
- An additional warning on each reading would ask for a confirmation each time where confirmations are on: `ConfirmationManager.should_request`, `min_warnings` 1.
- That the needle of the real meter stands where the next dial demands was checked in the image. Positions the needle has not reached since are calculated, not observed.

## Out of Scope

- `calculate_total` (design D6).
- Correcting a dial automatically from its contradiction: that would hide the fault.
- Contradictions in the modes `model` and `opencv`. They are normal there (0.15 on average).
