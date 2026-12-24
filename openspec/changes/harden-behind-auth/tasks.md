# Tasks

## 1. Write-only secrets

- [x] 1.1 Add `redact` and `restore` with the secret path list to `config_utils.py` (D1); verify tests for keep, replace, clear, environment references, comments and an orphaned placeholder
- [x] 1.2 Use them in `/api/config`, `/api/config/save` and `/api/mqtt/config`; verify a test that no response contains the stored password, and a regression test for an unrelated change in the YAML editor
- [x] 1.3 Use the stored password in `/api/mqtt/test` only for the saved host and port; verify tests for the same broker, another host and another port
- [x] 1.4 Mask camera credentials in responses, the ROI page and all logs, including `httpx` (D2); verify a test on captured log output for success and failure
- [x] 1.5 Update the MQTT form and ROI wizard: "password set", replace and clear; verify in a browser that saving without touching the field keeps the connection working

## 2. Outbound URL guard

- [x] 2.1 Add `url_guard.py` (D3); verify a table test of allowed and refused addresses, including decimal, hexadecimal, short and IPv6-mapped forms and names with mixed results
- [x] 2.2 Route all four fetches, the one-shot mode and the broker test through the guard; verify a test that fails if `httpx` is used elsewhere in the package
- [x] 2.3 Validate the camera URL on save in the YAML editor and the ROI wizard; verify the API answers 400 with a reason
- [x] 2.4 Show the dedicated error for an already configured refused URL (D4); verify on a throwaway instance with a loopback URL, and that a normal LAN camera still reads
- [x] 2.5 Add the refused ranges and the redirect rule to the README upgrade notes; verify the text matches the guard's table

## 3. Heavy jobs

- [x] 3.1 Add the job guard (D5) and use it for trigger, synthetic generation, mislabel scan and training start; verify tests for 409, 429 with `Retry-After`, and unaffected cyclic readings
- [x] 3.2 Limit the training queue to 200; verify the existing queue tests, a full curated matrix that is accepted completely, and a new test for a full queue
- [x] 3.3 Run the mislabel scan in a worker thread; verify `/health` answers within one second during a scan
- [x] 3.4 Show refusals in the UI; verify in a browser for each of the four actions

## 4. Headers and offline use

- [ ] 4.1 Add the headers middleware and `security.frame_ancestors` with its schema entry (D6); verify tests for pages, 401, 403, 404 and static files, with and without the setting
- [ ] 4.2 Serve htmx from `static/` (D7); verify no template refers to unpkg and the dashboard refreshes with external hosts blocked
- [ ] 4.3 Add the plain text fallback to the config editor; verify load, validate and save with the CDN blocked, and the normal editor with it reachable
- [ ] 4.4 Document framing in Home Assistant in the README; verify with a page on another origin that is allowed, and one that is not

## 5. Records and integration check

- [ ] 5.1 Mark AD-01 and AD-02 as superseded and record the DNS rebinding gap in `docs/decisions.md`; update BL-48, BL-53 and BL-62; verify the links resolve
- [ ] 5.2 Run unit, regression and integration tests and `ruff`, then walk through every page on a throwaway instance; verify there are no console or CSP errors
