# Acceptance results

Run on 2026-12-24 against throwaway containers. Repeat with `scripts/health_check.py` and
`scripts/dashboard_health_check.py`.

| Task | Check | Result |
|---|---|---|
| 1.x | Every reason, both trigger modes, grace period, manual value, reset, hanging reading | Unit tests passed |
| 2.x | Kill, clean stop, broker restart, publishing switched off and on, second and silent instance | Passed on a real broker and a real Home Assistant |
| 3.1 | Problem, last good reading and pipeline status in Home Assistant; retained values after its restart | Passed. `expire_after` is checked in the discovery message only, not by waiting 5 minutes |
| 3.2 | One recovery event per stale episode, two episodes | Unit test passed |
| 3.3 | README automations | Loaded without errors by the Home Assistant config check |
| 4.x | Stop and start, single failure, background tab, expired session, restart, update, 360 px and desktop in both themes | Passed in Chrome, 5 of 5 runs |
| 5.1 | October outage: 10 rejections, then a killed service | Passed: problem with reason, then offline and unavailable |
| 5.2 | 1413 unit and regression tests, 33 integration tests, `ruff`, login browser checks, `debug_clean.sh`, `oneshot_test.sh` | Passed |
| 5.3 | Instance that feeds Home Assistant | Updated on 2026-12-24 with the maintainer's approval, about 6 seconds without a service; readings accepted, `online` and a healthy result on the broker. **Open: maintainer** confirms history and new entities |
