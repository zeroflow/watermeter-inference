# Design

## Context

- `auth_middleware.py` and `body_limit.py` log the decoded path. The fix was ready (`ce64a08`) and was only reverted for reasons of scope.
- `config_store.py` keeps the mode of the file, also for its temporary file and the backup. The mode came from `cp`.
- The entrypoint gives `/config` to `PUID`/`PGID` at every start. The app runs as this user.
- `url_guard.py` looked up the name, and httpx looked it up again.

## Goals / Non-Goals

**Goals:** close the four findings without a manual step for existing installs, and without a reading that stops because of them.

**Non-Goals:** new settings; protection against the owner of the camera address.

## Decisions

### D1: One function for text of an anonymous client

`one_line()` escapes everything that is not printable, over the whole message. So the path, the `Origin` and `Sec-Fetch-Site` headers are covered together. The client address goes through it too, because uvicorn takes it from `X-Forwarded-For` if the sender is a trusted proxy. No other log line has text from a request without a login.

A filter for all log lines was not chosen: it would also break tracebacks.

### D2: Only the mode 0644 is changed

| Mode of the existing file | On saving |
|---|---|
| 0644, file belongs to the user of the app, no access list | 0600 |
| every other mode | stays: somebody has set it |
| 0644 with an access list | stays: 0600 would lock out the users it names |
| 0644, other owner (network share, app started as root) | stays: the app could lose access |

0644 is what older versions left behind, so it says nothing about what the owner wants. Somebody who wants to share the file has a way that stays: a group (0640) or an access list. Changing the mode at every start was not chosen: a save is an action of the owner. Only the installation of a start model writes the file at a start. The log names the change once.

The mode is changed before the new content is written, so the temporary file, the backup and a file that is written in place are private from the start. If the app cannot read and write the file afterwards, the old mode comes back. A file system that refuses or ignores modes never makes a save fail.

### D3: The connection goes to the checked address

`check_host()` returns the addresses. The request uses one of them as its host. The `Host` header and the name for the certificate (`sni_hostname`) stay those of the URL.

- **Several addresses:** in the order of the resolver, the next one only if no connection was made. All but the last get 3 s, so a dead IPv6 address does not use up the time of the reading; the last gets the whole timeout. The one that answered is tried first for the other images of the reading, so they share a connection.
- **Redirects:** are not followed, as before. There is no second address to check, and the message names the host and not its address.
- **Proxy:** httpx would give the request to a proxy from the environment, which connects by itself. So these variables are not used. `SSL_CERT_FILE` still works.
- **MQTT test:** connects to the checked addresses in turn. The saved broker is not checked and keeps its name.

A network backend for httpcore would also do this, but httpx offers no public way to set one.

### D4: 32 MB for an answer

A JPEG of an ESP32-CAM has less than 1 MB, one of 12 megapixels up to about 10 MB, an uncompressed 4K image about 25 MB. 32 MB is above all of them and does no harm in memory. The app asks for an unpacked answer. A camera that packs it all the same is unpacked by the app itself, one layer of gzip or deflate and never beyond the limit: httpx would unpack a whole piece first, and several layers in one go. Every other packing is a fetch error. Both the received and the unpacked bytes are counted, piece by piece; a `Content-Length` above the limit is refused at once, a missing or wrong one does not matter.

`AnswerTooLarge` is one of `FETCH_ERRORS`, so the wizard and the reload of the reference image show it like other failed fetches. In a reading it takes the way of the time limit: the whole reading fails, the last value stays, and Home shows the text. The log has no traceback.

## Risks

- A mode that somebody wants to be exactly 0644 does not stay. The README says what to use instead.
- A file created by hand with 0664 stays readable for all. It cannot be told from an intended mode.
- The address that answers after more than 3 s is given up if the name has others. Connections in a home network are far faster.
