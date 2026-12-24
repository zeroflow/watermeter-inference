# Design

## Context

See proposal.md for motivation. Most of the `admin-auth` spec describes behavior that already works; only the seed, storage, form, throttle and password-change scenarios need code. The findings with file references and suggested fixes are in `.planning/phases/01-auth-core-and-test-script-plumbing/01-REVIEW.md`, the pending checks in `01-UAT.md` next to it.

## Goals / Non-Goals

**Goals:** close every open item with a fix, a documented decision or a recorded result, and restore a green, order-independent local suite.

**Non-Goals:** no redesign of sessions or the middleware; no new login features.

## Decisions

### D1: A failed seed is its own state
`bootstrap_from_env` reports "applied", "not supplied", "ignored" or "failed". A failed seed sets an in-process flag, and the auth state reads `UNAVAILABLE` while the flag is set and no `auth.json` exists. The middleware already answers 503 for `UNAVAILABLE`, so no new gate logic is needed. As soon as `auth.json` appears, the file wins, so the recovery command works without a restart.

Alternative: show the seed error on the open setup page. Rejected, because the instance would still be claimable by anyone.

### D2: Exclusive create as the fallback for hard links
Keep `os.link` as the first choice, because readers never see a partial file. On `EPERM`, `ENOTSUP`, `EOPNOTSUPP`, `EMLINK` or `EXDEV`, create the file with `O_CREAT | O_EXCL`. A reader may briefly see an incomplete file as `UNAVAILABLE`; that fails closed. `setup_submit` turns any other `OSError` into a message on the setup page.

### D3: Normalize only the throttle key
IPv6 addresses collapse to their /64 network and IPv4-mapped addresses to plain IPv4. The log keeps the full address.

### D4: Password change checks the verified record
`replace_password` takes the record that was verified and refuses if the stored one differs. The epoch alone is not enough: deleting `auth.json` and running setup again starts at epoch 1. The check runs again right before the file is swapped, because the recovery command is another process.

### D5: Info findings
| Finding | Resolution |
|---|---|
| IN-01 proxies share one key | Correct the comment; the README explains that `FORWARDED_ALLOW_IPS` must name only the proxy |
| IN-02 logout does not revoke a copied cookie | Text on the Account page and in the README |
| IN-03 double submit | Disable the button on submit in login and setup |
| IN-04 `.env` quoting | `debug.sh` reads the variables without shell expansion |
| IN-05 silent script exits | Print the failing step |
| IN-06 change during reset | D4 |

### D6: Import cv2 once, stub nothing that is installed
The suite breaks because test modules remove and re-import `cv2` through `sys.modules`, and `cv2` cannot be initialized twice in one process. `conftest.py` imports the real `cv2` once and test files stop editing it. Remaining stubs of `watermeter_service` and `inference` go through `monkeypatch`, so they are undone after each test. A CI job runs the suite in random order to keep it that way.

Alternative: one process per test file. Rejected: slower, and it hides the leak.

### D7: Slow integration tests scale instead of being skipped
Training tests use a smaller dataset slice and one epoch, with a timeout that an environment variable can raise. The benchmark cancel test accepts "completed before cancel" as an outcome.

## Risks / Trade-offs

- [An operator with a bad seed is locked out after the update] → The log states the reason and the recovery command; the README upgrade note mentions it.
- [Removing stubs makes unit tests slower] → Measure before and after; the suite must stay below 2 minutes in CI.
- [Rebuilding the debug container interrupts the readings it publishes] → Announce it, keep `data_debug/`, and check the first reading afterwards.

## Migration Plan

Ship through the normal `main` push. Rollback is the previous image; the format of `auth.json` does not change.
