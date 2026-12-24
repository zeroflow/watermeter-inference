# Acceptance results

Numbers refer to the 8 pending checks in the Phase 1 `01-UAT.md`. Run on 2026-12-24 against throwaway containers
built from this change. Repeat the browser checks with `scripts/auth_browser_check.py`.

| # | Check | Result |
|---|---|---|
| 1 | Login over plain HTTP | Automated part passed in Chrome over a non-localhost address: cookie not Secure, HttpOnly, polling without 403. Maintainer: confirmed on the debug instance |
| 2 | Two instances side by side | Passed: two cookies, logout of one keeps the other |
| 3 | Session loss while polling | Passed: next poll opens `/login?next=%2F`, login returns to the dashboard, no login HTML in a fragment |
| 4 | Browser restart, password change with two browsers | Passed: still logged in after a restart; A stays logged in, B is sent to login |
| 5 | Setup page in both themes, interactive recovery command | Screenshots in both themes and a scripted terminal session passed. Maintainer: recovery command confirmed on the debug instance; setup page accepted on the basis of the screenshots, not opened |
| 6 | Navigation at 360 and 390 px | Passed in an emulated phone, both themes. Maintainer: confirmed on a real phone |
| 7 | Integration tests | Passed: 33 of 33 in 47 s (before: 29 passed, 4 failed) |
| 8 | CSRF verdict depends only on the request, no off switch | Passed: 4032 combinations in two random orders, plus a check that the gate reads no such setting |

Further checks: 1335 unit and regression tests in random order, `ruff`, `debug_clean.sh`, `oneshot_test.sh`, a seed
with `$`, `#` and spaces through `debug.sh`, failed seeds (too short, missing file) and an unwritable data directory in
real containers.

The benchmark accuracy gate (90 %) applies only to trained models. The model shipped with the image is a bootstrap model
documented with about 30 % accuracy, so a self-started test container can never reach it.

## Debug instance (task 5.3)

Rebuilt on 2026-12-24 with the maintainer's approval; about 8 seconds without a service. `/health` answers, MQTT is
connected and automatic readings are accepted again. The old baseline was corrected by hand in the web UI after two
rejected readings, so the automatic forward re-anchor was **not** exercised on this instance.

The maintainer confirmed that Home Assistant shows the current value.
