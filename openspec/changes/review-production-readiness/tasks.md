# Tasks

## 1. Preparation

- [x] 1.1 Check that the five earlier changes are archived and CI on `main` is green; verify with `openspec list` and the CI status
- [x] 1.2 Create the report in `docs/reviews/` with the rating table (D1); verify it is committed without private data

## 2. Technical review

- [ ] 2.1 Reading correctness: total, carry, plausibility, re-anchoring, correction; verify by replaying archived frames and listing every difference
- [ ] 2.2 Security: login, secrets, URL guard, paths, uploads, dependencies and image vulnerabilities; verify each finding is reproduced
- [ ] 2.3 Reliability: camera, broker, disk full, clock change, restart during each step; verify the health result in each case
- [ ] 2.4 Upgrade: start the new image with config and data from an October version; verify settings, models, reading and entities are kept
- [ ] 2.5 Tests: compare every spec scenario with an existing test; verify gaps are listed and rated

## 3. Usability review

- [ ] 3.1 Walk through the six tasks (D3) on desktop and phone width in both themes; verify notes and screenshots for each
- [ ] 3.2 Check keyboard use, focus, contrast and labels on the main pages (part of BL-72); verify findings are rated
- [ ] 3.3 Maintainer: do tasks 1 and 3 without help; verify every hesitation is noted
- [ ] 3.4 Check that README and DOCKER.md suffice for a new user, including hardware needs (BL-50); verify by following the Quick Start on a clean directory

## 4. Trial run

- [ ] 4.1 Run the finished version for at least 72 hours (D4), with the maintainer reading the meter at start and end; verify the pass criteria from the logs and Home Assistant history
- [ ] 4.2 Do the three planned interruptions; verify each was reported and cleared

## 5. Resolve and decide

- [ ] 5.1 Fix blockers and majors, each with a test, and use a separate change where specified behavior changes; verify each fix is linked in the report
- [ ] 5.2 Repeat the affected checks after the fixes; verify the report shows the final state
- [ ] 5.3 Move minor findings to `backlog.md`; verify each has an id
- [ ] 5.4 Maintainer: decide on production readiness; verify the decision and accepted majors are recorded in the report
