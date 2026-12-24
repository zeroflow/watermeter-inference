# Design

## Context

See proposal.md for motivation. Earlier material to reuse: `docs/plans/2026-02-22-persona-evaluation.md`, `docs/plans/2026-02-22-full-code-review.md` and `.planning/codebase/CONCERNS.md`. Several of their findings are outdated and need checking against the code.

## Goals / Non-Goals

**Goals:** a decision that rests on evidence and can be repeated.

**Non-Goals:** a formal security audit. The README keeps its warning not to expose the app to the internet.

## Decisions

### D1: What counts as a big issue

| Rating | Technical | Usability | Consequence |
|---|---|---|---|
| Blocker | Wrong value published without a flag, data loss, login bypass, exposed secret, service does not recover by itself | A main task cannot be completed, or the user is misled about the reading | Fix before the decision |
| Major | Failure with a workaround, or a missing test for a core path | A main task needs outside help | Fix, or the maintainer accepts it in writing |
| Minor | Everything else | Everything else | Backlog |

Production ready means no open blocker, and every open major accepted by the maintainer.

### D2: Reviewers do not review their own work
The technical review runs in fresh contexts that get the code and the specs, but not the authors' conclusions. Areas: reading correctness, security, reliability, configuration and upgrades. Each finding needs a reproduction or a failing test before it is rated.

### D3: Usability by task, not by page
Main tasks, each on desktop and at 360 to 390 px width, in both themes:

1. First start to first accepted reading
2. Update of an existing install
3. Notice and fix a wrong or missing reading
4. Change the MQTT connection
5. Label images and train a model
6. Recover a forgotten password

For each: can it be completed with the UI and README alone, where does the user hesitate, are errors understandable. The maintainer does at least tasks 1 and 3 without help, because the authors know the app too well.

### D4: Trial run
At least 72 hours on the debug instance with the real camera. Pass criteria: no unexplained gap, no wrong accepted value compared with two manual meter readings, no unnoticed problem, stable memory. One planned interruption each of camera, broker and container must show up in Home Assistant and clear by itself.

## Risks / Trade-offs

- [The review finds more than expected] → Ratings decide; only blockers and unaccepted majors delay the decision.
- [The trial instance feeds the real Home Assistant] → Announce planned interruptions.
