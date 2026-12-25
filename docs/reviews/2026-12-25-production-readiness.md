# Production readiness review

Plan: `openspec/changes/review-production-readiness/`. Started 2026-12-25. Status: **in progress**.

## Rating

| Rating | Technical | Usability | Consequence |
|---|---|---|---|
| Blocker | Wrong value published without a flag, data loss, login bypass, exposed secret, service does not recover by itself | A main task cannot be completed, or the user is misled about the reading | Fix before the decision |
| Major | Failure with a workaround, or a missing test for a core path | A main task needs outside help | Fix, or the maintainer accepts it in writing |
| Minor | Everything else | Everything else | Backlog |

Production ready means no open blocker, and every open major accepted by the maintainer.

## Findings

| ID | Area | Rating | Finding | Evidence | State |
|---|---|---|---|---|---|

## Checks

| Task | Check | Result |
|---|---|---|
| 1.1 | Earlier changes archived, CI on `main` green | Passed on 2026-12-25: all earlier changes archived, CI green for `34e3551` |
| 2.1 | Reading correctness | |
| 2.2 | Security | |
| 2.3 | Reliability | |
| 2.4 | Upgrade from an October version | |
| 2.5 | Spec scenarios compared with tests | |
| 3.1 | Six main tasks, desktop and phone, both themes | |
| 3.2 | Keyboard, focus, contrast, labels | |
| 3.3 | Maintainer does tasks 1 and 3 without help | |
| 3.4 | README and DOCKER.md for a new user | |
| 4.1 | Trial run of at least 72 hours | |
| 4.2 | Three planned interruptions | |

## Decision

Open.
