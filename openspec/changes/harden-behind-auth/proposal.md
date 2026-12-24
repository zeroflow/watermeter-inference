# Proposal

## Why

The login keeps strangers out, but the app still hands the MQTT password in clear text to every logged-in browser, fetches any URL the server can reach, and depends on a public CDN to show the dashboard. This is GSD Phase 2 (HARD-01 to HARD-10).

## What Changes

- The MQTT password and credentials in the camera URL are write-only: the UI shows that they are set, never their value, and saving other settings keeps them.
- Camera URLs that point at loopback, link-local, multicast or reserved addresses are refused, and redirects are not followed. LAN cameras keep working.
- Heavy jobs cannot be stacked: synthetic generation, manual trigger and mislabel scan refuse a second run; the training queue gets a limit of 200 waiting jobs; rapid repeats are slowed down.
- Every response carries security headers. Framing by other sites is refused unless configured.
- htmx is served by the app, and the config editor falls back to a plain text field when its CDN is unreachable.
- `docs/decisions.md` records that AD-01 and AD-02 are superseded.
- **BREAKING** for scripts: `/api/config` and `/api/mqtt/config` no longer return secret values.
- **BREAKING** for installs whose camera URL uses a refused address or a redirect: readings stop with a clear error until the URL is changed.

## Capabilities

### New Capabilities
- `secret-protection`: how stored credentials are hidden, kept, replaced and cleared.
- `outbound-url-guard`: which addresses the server may contact for images and connection tests.
- `heavy-job-limits`: limits on compute-heavy actions.
- `browser-hardening`: security headers and operation without internet access.

### Modified Capabilities

None. `admin-auth` is unchanged.

## Assumptions

- **Secrets are returned in clear text.** Verified: `GET /api/config` returns the raw file (`routes/config.py`), `GET /api/mqtt/config` returns the whole `mqtt` section (`routes/mqtt.py`), and the UI puts the password into the form (`static/mqtt-config.js`).
- **The camera URL is written to the log.** Verified: `image_pipeline.py` and `routes/roi.py` log it, and `roi_config.html` renders it.
- **The training queue is a wanted feature.** Verified: a second start is queued and an integration test covers it. HARD-07 asks for a refusal; this change keeps the queue and limits its length instead. Matrix training queues many jobs on purpose (72 for all curated models), so the limit of 200 only stops a runaway script.
- **Synthetic generation already refuses a second run with 409.** Verified in `routes/synthetic.py`.

## Out of Scope

- Pinning the connection to the checked address (DNS rebinding); recorded as an accepted gap.
- A strict CSP without inline scripts, bundling the Monaco editor (BL-56), and MQTT over TLS (BL-37).

## Impact

- Code: `config_utils.py`, `routes/{config,mqtt,roi,models,training,synthetic,service,pages}.py`, `image_pipeline.py`, `oneshot.py`, `app.py`, new modules for the URL guard and headers, `static/` and the config and ROI templates.
- Config: new optional key `security.frame_ancestors`.
- Docs: `README.md`, `docs/decisions.md`, `backlog.md` (BL-48, BL-53, BL-62).
