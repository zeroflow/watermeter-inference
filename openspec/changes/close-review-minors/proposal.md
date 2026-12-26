# Proposal

## Why

Four minor security findings of the readiness review are still open: a client without a login can add false lines to the log (S-m3), `config.yaml` with its passwords is readable for every user of the host (S-m4), the address check and the connection look up the camera name separately (S-m6), and a camera answer of any size is read into memory (S-m7).

## What Changes

- Text of a request that was not logged in is escaped before it is logged.
- `config.yaml` is created with mode 0600. A save changes the old default 0644 to 0600; every other mode stays.
- A camera fetch and the MQTT test connect to an address that was checked. A proxy from the environment is not used for the camera.
- A camera answer is read in pieces, up to 32 MB. A larger one is a failed reading with this reason on Home.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `outbound-url-guard`: connect only to checked addresses; limit for the size of an answer.
- `configuration-storage`: who can read the file.
- `admin-auth`: a refused request cannot forge log lines.

## Impact

- `log_text.py` (new), `auth_middleware.py`, `body_limit.py`, `routes/auth.py`, `config_store.py`, `docker-init.sh`, `url_guard.py`, `mqtt_login.py`, `routes/mqtt.py`, `image_pipeline.py`, `watermeter_service.py`, README.
- No new dependency, no new setting.
- Noticeable for existing installs, with upgrade notes in the README: another user of the host who only had access through 0644 loses it with the next save, and a camera that can only be reached through a proxy cannot be used any more.

## Assumptions

- Older versions created `config.yaml` with 0644 (`cp` in `docker-init.sh`, umask 022 of the image).
- httpx checks the certificate against `sni_hostname` if it is given (`httpcore/_async/connection.py`, and a test with a real certificate).
- uvicorn writes the path in its access log percent-encoded (`get_path_with_query_string`).

## Out of Scope

- The decoded size of an image: a small file can still have many pixels.
- The saved MQTT broker. The service connects to it by name and without a check, as before.
- The other minor findings of the security review.
