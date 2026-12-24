# Design

## Context

See proposal.md for motivation. Config is stored in one YAML file edited through three paths: the YAML editor, the MQTT form and the ROI wizard. Images are fetched in four places: twice in `image_pipeline.py` and twice in `routes/roi.py`. Background is in `.planning/research/` (`PITFALLS.md`, `ARCHITECTURE.md`).

## Goals / Non-Goals

**Goals:** one place for each protection, so a new route cannot forget it. No new runtime dependency.

**Non-Goals:** encrypting `config.yaml`; hiding secrets from someone with host access.

## Decisions

### D1: Redaction and restore live in `config_utils.py`
One list of secret paths (`mqtt.password`, credentials in `images.src`) and one placeholder constant. `redact(config)` runs before anything leaves the server; `restore(submitted, stored)` runs before anything is saved and raises if a placeholder has no stored counterpart. All three edit paths use both.

- YAML editor: load, redact, dump with ruamel. Saving already goes through the same round trip, so formatting is unaffected.
- MQTT form: an absent or placeholder password means keep, an explicit clear flag removes it, anything else replaces it.
- Camera URL: user info and every query value are masked, except values of a short list of harmless names (size, channel, quality and similar), because cameras use too many names for credentials to list those. The same applies to `name=value` text in the path and to the fragment. The mask is restored only if scheme, host and port are unchanged. A URL that cannot be parsed reliably, or that has an `@` behind the authority, is masked as a whole.
- A secret may exist only at its own path: if a YAML alias or merge key supplies the value there or uses it in another place, the config is neither shown nor saved, and the message names the section to write out. The path decides, not the value, because a placeholder or a plain camera address can stand for a secret or become one. The check runs on the restored config directly before it is written. The service still runs with such a file. Other aliases and merge keys are kept.
- After redacting, the resulting text is parsed again and compared with the original by code that does not depend on the redaction. If a secret is left, the answer is an error instead of the config.
- The MQTT password is likewise restored only if broker and port are unchanged; otherwise saving is refused and asks for it.
- Credentials from the environment are locked to the saved broker. `MQTT_PASSWORD` overrides the config for whichever broker is saved, so a changed broker would receive it. While it is set, or while the resulting username or password contains a `${VAR}`, both save routes refuse another broker or port; `config.yaml` on the host is the only way. No broker, an empty one and the shipped `192.168.x.x` count as not saved, for the first setup. A `config.yaml` that cannot be read counts as a changed broker, otherwise damaging the file would open the lock. Once a broker is saved, the web routes only keep a reference that is stored in the same field, and refuse to add or change one: otherwise two saves (another broker, then a reference) and a connection test would send the value elsewhere. For the same reason a saved broker cannot be removed there. Setting a variable needs access to the host anyway.
- Broker, port and credentials are compared as PyYAML reads the text that will be written, because the service uses PyYAML and ruamel reads some numbers differently. A config that cannot be read back is therefore refused before it is written.
- `${VAR}` names in the MQTT username and password must start with `MQTT_`, on save and in the connection test, so the form cannot reach unrelated variables. The service does not check this. The test resolves a reference only for the saved broker and only as stored in the same field. A username or password that is not text is refused, because it could hide a reference. On a first setup the answer says to save first and test then.
- Clearing in the form stores an empty string, because ruamel drops the comments behind a deleted key.

Alternative: move secrets to a separate file. Cleaner, but it changes the config layout of existing installs; it stays in the backlog as SEC-03.

### D2: Log redaction at the source and for httpx
Code that logs the camera URL uses a masking helper. The `httpx` logger is raised to WARNING, because it logs full request URLs at INFO. `httpcore` is raised too, because it logs response headers at DEBUG. Error messages of `httpx` can quote the URL, so `describe_fetch_error` replaces them. Task 1.4 confirms this with a test on captured output.

### D3: One guarded fetch function
`url_guard.py` offers `check_url` (syntax, scheme, resolve, classify every address) and `fetch` (check, then request with redirects off). All four places use `fetch`. A policy refusal raises its own error type; a DNS or connection failure keeps the existing error path. IPv6-mapped addresses are unwrapped before classification, and the host is parsed by the same library that sends the request.

Check-then-fetch leaves a DNS rebinding gap. Accepted: only the logged-in admin can set the URL. It is recorded in `docs/decisions.md`.

### D4: Policy refusals are permanent errors
A refused URL sets a dedicated error in the service state and is logged once, not on every cycle. The dashboard shows it with a link. It also becomes a reason of the health result (`watermeter/health.py`), ranked right after an unfinished setup.

### D5: Job guard as a small helper
A helper combines "already running" (409) and a cool-down (429, `Retry-After`) per action name. Cool-downs: manual trigger 5 s, others 10 s. They are constants, not config. A cool-down counts from the accepted start, so a refused attempt does not extend it. The mislabel scan moves to a worker thread and uses its own infer request, because OpenVINO refuses two threads on the same one.

For training, the cool-down applies only to a start that would run at once. While a job runs or waits, further starts go to the queue without a cool-down, so matrix training can post its jobs back to back. The training slot is taken from the moment a job is accepted until the queue is empty after it. Checking the slot, checking the cool-down and starting or queuing the job happen under one lock.

The queue holds up to 200 waiting jobs (one constant). A waiting job is only a small config and jobs run one after another, so the limit is a stop for a runaway script, not a load limit. All curated models for both types and all resolutions are 72 jobs. If a matrix does not fit, the page says how many jobs were not queued and why, and that the automatic benchmark, which the last job carries, will not run.

htmx drops error responses, so the dashboard swaps in the 409, 429 and 503 answers to Read Now itself.

### D6: Headers in a pure ASGI middleware outside the auth gate
Placed outermost, so 401, 403 and 503 responses carry the headers too. The CSP allows inline scripts and styles, because eight templates use inline handlers; it still blocks foreign scripts, objects, base tags and framing.

New config field `security.frame_ancestors`: list of origins, default empty, meaning only the app itself. Schema entry in `CONFIG_SCHEMA`; absent section means default.

### D7: Vendor htmx at the version in use
Copy 1.9.10 into `static/` with its license and a checksum in the README of that folder. The Phase 1 browser checks were made with this version. An upgrade is a separate step.

## Risks / Trade-offs

- [The placeholder ends up in the file] → `restore` refuses it; a regression test covers every edit path.
- [A user keeps a password in a YAML comment] → Not detected; the README says so.
- [The guard blocks a working camera] → Private ranges are allowed, the error names the reason, and the README upgrade note lists the refused ranges.
- [The CSP breaks the config editor] → Browser check with and without the CDN before release.

## Migration Plan

No data migration. Rollback is the previous image; `security.frame_ancestors` is ignored by older versions.
