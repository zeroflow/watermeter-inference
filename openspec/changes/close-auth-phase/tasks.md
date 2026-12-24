# Tasks

## 1. Reliable test suite

- [x] 1.1 Import `cv2` once in `tests/unit/conftest.py` and remove the `sys.modules` edits of `cv2` from the unit files (D6); verify `pytest tests/unit` collects without errors locally
- [x] 1.2 Convert the remaining module stubs to `monkeypatch`; verify each unit file passes when run alone
- [x] 1.3 Add a random-order run to the dev requirements and both `ci.yml` files; verify three different seeds pass
- [x] 1.4 Run `tests/regression` in both `ci.yml` files (BL-36, mark it done in `backlog.md`); verify the CI log shows the regression tests

## 2. Review warnings

- [x] 2.1 Failed seed state (D1), including the corrected startup log text; verify tests for a short seed, an unreadable file, a failing store and recovery by command
- [x] 2.2 Exclusive-create fallback and setup error message (D2); verify tests with a simulated `EPERM` on link, a race on the fallback and a read-only directory
- [x] 2.3 Refuse forms with too many fields with 413; verify a test with 25 fields on `/login` and `/setup`
- [x] 2.4 Normalize the throttle key (D3); verify tests for one /64, two /64 networks, IPv4 and IPv4-mapped addresses, and that the log shows the full address

## 3. Info findings

- [x] 3.1 Epoch check on password change (D4); verify a test that resets the password during a change
- [x] 3.2 Disable the submit button on login and setup, and add the logout text to the Account page; verify with a template test and in a browser
- [x] 3.3 Harden `debug.sh`, `debug_clean.sh` and `scripts/auth_smoke.sh` (IN-04, IN-05); verify a seed containing `$`, `#` and a space logs in, and that an unreachable URL prints a FAIL line
- [x] 3.4 Update the README (seed failure, `FORWARDED_ALLOW_IPS`, sessions) and `.env.example`; verify every documented command runs as written

## 4. Integration tests

- [x] 4.1 Shrink the training tests and make their timeout configurable (D7); verify `test_training.py` passes on this host
- [x] 4.2 Remove the race from `test_benchmark_cancel`; verify 10 consecutive passes

## 5. Acceptance and sign-off

- [x] 5.1 Automate acceptance checks 2, 3 and 4 (two instances, session loss, two browsers) in a real browser against throwaway instances; verify screenshots or a log for each
- [x] 5.2 Check that the CSRF decision depends only on the request, with a property-style test (check 8); verify the test passes
- [ ] 5.3 Rebuild the debug container after telling the maintainer; verify `/health` answers and the next reading is accepted
- [ ] 5.4 Maintainer: log in from another device over plain HTTP, check the setup page in both themes, run the interactive recovery command, and view the navigation on a phone (checks 1, 5 and 6); verify each result is noted here
- [x] 5.5 Run unit, regression and full integration tests, `ruff`, `debug_clean.sh` and `oneshot_test.sh`; verify all pass (check 7)
