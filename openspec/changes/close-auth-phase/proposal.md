# Proposal

## Why

The admin login (GSD Phase 1, AUTH-01 to AUTH-15) is built and running, but was never signed off: 8 acceptance checks are pending and all 10 code review findings are open. Two of those findings weaken the login itself, and the local unit suite no longer runs cleanly, so later changes would have no reliable safety net.

## What Changes

- Fix the four review warnings:
  - WR-01: a password seed that was supplied but could not be applied no longer leaves the setup page open.
  - WR-02: the first password can be created on filesystems without hard links; a storage failure shows a reason instead of a bare 500.
  - WR-03: a form with too many fields is refused instead of causing a 500.
  - WR-04: the login throttle treats an IPv6 /64 network as one client.
- Fix or document the six info findings (IN-01 to IN-06).
- Make the unit suite independent of test order and environment, and run the regression tests in CI (BL-36).
- Make the four slow or racy training and benchmark integration tests reliable on CPU-only hosts.
- Work through the 8 pending acceptance checks and record the results.
- Record the login contract as an OpenSpec capability, so it no longer lives only in the GSD archive.

## Capabilities

### New Capabilities
- `admin-auth`: single-password login for the whole web UI and API: setup, sessions, refusal of anonymous and cross-site requests, throttling, seeding and recovery.

### Modified Capabilities

None. There are no main specs yet.

## Assumptions

- **The gate is active and has no off switch.** Verified: `watermeter/app.py` installs `AuthMiddleware` unconditionally; the Phase 1 verification report confirms it on live instances.
- **The local unit suite fails at collection.** Verified 2026-12-24: `pytest tests/unit` stops with 6 errors, `partially initialized module 'cv2'`. CI passed on the same commit.
- **Test results depend on order.** Verified: `test_calibration_routes.py` passes alone but fails in a different file mix; one test in `test_synthetic_routes.py` fails when the file runs alone.
- **The 4 failing integration tests are not auth failures.** Taken from the Phase 1 verification report, not re-run.

## Out of Scope

- Per-session revocation, multi-user accounts, API tokens and proxy authentication.
- Secrets, SSRF and security headers (`harden-behind-auth`).

## Impact

- Code: `watermeter/auth.py`, `auth_middleware.py`, `ratelimit.py`, `routes/auth.py`, `app.py`, login and setup templates.
- Tests and CI: `tests/unit/conftest.py`, the unit files that edit `sys.modules`, `tests/integration/`, both `ci.yml` files.
- Scripts and docs: `debug.sh`, `debug_clean.sh`, `scripts/auth_smoke.sh`, `.env.example`, `README.md`.
- Operators with an invalid password seed see HTTP 503 instead of an open setup page after the update.
