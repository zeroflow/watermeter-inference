# Proposal

## Why

"Production ready" means: reviewed technically and for usability, with no big issues left. The earlier changes fix known problems. This change checks the result as a whole and ends with a decision by the maintainer.

## What Changes

- An independent technical review of the whole app, not only of the changes since October.
- A usability review of the main tasks, on desktop and phone.
- A trial run over several days with real readings.
- Every finding is rated. Big issues are fixed before the decision; the rest goes to the backlog.
- Docs are checked against the finished state.
- A short report in `docs/reviews/` with findings, evidence and the decision.

## Capabilities

### New Capabilities

None. The review itself does not change behavior. A fix that changes specified behavior gets its own change.

### Modified Capabilities

None.

## Assumptions

- **The five earlier changes are applied and archived.** Precondition; checked in task 1.1.
- **Production ready does not include a deployment or a release tag.** Confirmed by the maintainer on 2026-12-24.

## Out of Scope

- Setting up a production instance on port 8001 and tagging a release. Both are possible next steps after the decision.
- New features.

## Impact

- `docs/reviews/`, `backlog.md`, `README.md`, `DOCKER.md`; code only through fixes.
