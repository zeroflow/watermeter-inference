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
| F2 | Reliability | Blocker | `alignment.method: features` switched itself off when the reference image was missing or damaged and fewer than two markers existed. With `/data` lost and the camera moved, a wrong value was published with the problem off. | Image shifted by 8 %, then the reference emptied, deleted, and all of `/data` lost: no new value is published, the problem names the missing or damaged reference and the repair. | Fixed in `flag-hidden-faults`. Verified on 2026-12-25 on one image built from `3c2c057` |
| F3 | Reliability | Blocker | A camera that kept serving an old image was reported as current. | Same bytes for longer than the limit (1 min in the test): the problem `image_repeated` came after 68 s and ended with the first new image. 100 s with changing bytes: no problem. One picture after a reset does not become the first value. | Fixed in `flag-hidden-faults`. Verified on 2026-12-25 on one image built from `3c2c057` |
| F4 | Reliability | Major | A value that could not be stored was only logged; after a restart an older one was back with the problem off. | `/data` full (tmpfs of 1 MB) and read-only: the value is published, the problem names the cause, setting and resetting answer 500, and a restart on the full disk shows the older value with the problem on. With space again the last value is stored, also after a failed reading. | Fixed in `flag-hidden-faults`. Verified on 2026-12-25 on one image built from `3c2c057` |
| F5 | Reliability | Major | The config editor saved settings with which the app did not start again. | Text as interval is refused with the name of the setting. A missing `logging` section, `level: info`, a number as text and an empty limit are saved, and the app starts with them. With an unusable value already in the file it starts with the default and names the setting in the log and on the Config page; an unusable dial region stops the readings with the problem on. Each of the 11 sections removed: the app starts. Invalid or empty YAML still ends the start, now with one message that names the file and the repair, and the line for a syntax error. | Fixed in `flag-hidden-faults`. Verified on 2026-12-25 on one image built from `3c2c057` |
| F6 | Reliability | Major | Damaged statistics files stopped the whole service. | `metrics.json`, `failure_history.json` and `collection_counts.json` empty, cut off, binary and with a wrong structure, 21 cases: the app starts and reads every time. A damaged file that is read is kept as `.damaged`. | Fixed in `flag-hidden-faults`. Verified on 2026-12-25 on one image built from `3c2c057` |
| F7 | Reliability | Major | A full or read-only `/training` stopped the readings. | Full (tmpfs of 1 MB): 8 of 8 readings accepted without a problem, no empty image left, the Label page names the cause and saving goes on once there is space. Read-only directory with the collection on: the same readings and the same line. | Fixed in `flag-hidden-faults`. Verified on 2026-12-25 on one image built from `3c2c057` |
| F8 | Reliability | Major | A clock that was ahead at the start silenced the age check. | Clock two days ahead at the start, corrected, then no more triggers: the problem came after 274 s (limit 1 min, checked once a minute, start-up time 5 min). Clock set back by 2 h between readings and before a restart: the age stays right or counts as unknown, and catching up after a jump is not blocked (this also closes F18). | Fixed in `flag-hidden-faults`. Verified on 2026-12-25 on one image built from `3c2c057` |
| F9 | Reliability | Major | A recognition call that hung stopped everything, and nothing restarted it. | Injected hang: the web UI answers in 0.05 s, the problem is published 125 s after the hang began, the container restarts once and reads on from the stored value. A hang that comes back after the restart: the app stays up for 10 minutes with the problem on in all 56 looks, and does not restart again. | Fixed in `flag-hidden-faults`. Verified on 2026-12-25 on one image built from `3c2c057` |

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
