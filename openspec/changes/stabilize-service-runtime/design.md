# Design

## Context

See proposal.md for motivation. Readings are serialized by an `asyncio.Lock`. The reading runs on the event loop and hands image work to threads; a thread that has started cannot be cancelled. `config.yaml` is loaded with PyYAML for the service and with ruamel for edits.

## Goals / Non-Goals

**Goals:** fix each weakness where it occurs, with a test that fails before the fix.

**Non-Goals:** restructuring the service.

## Decisions

### D1: Reset and manual value take the processing lock
Both become coroutines that acquire the lock. HTTP callers wait, limited by D2. The MQTT reset is scheduled on the event loop. This replaces the current 409 for a manual value during a reading. The lock is fair, so a reset that waits runs before a further reading that waits as well (D3): that reading sets the new baseline. A request is not dropped when its browser goes away.

### D2: Time limit on the fetch phase
`asyncio.timeout` wraps the whole fetch. Inference and image work are local and bounded, and cancelling their threads is not possible. New key `images.max_fetch_seconds`: default 120, with a schema entry; absent means default. With separate images the limit covers all of them, and images that arrived before it are not used. The limit sits in `ImagePipeline`, so the one-shot mode has it too. A value that is not a positive number counts as absent and is logged. The health result names the limit.

### D3: Merge triggers with a pending flag
A trigger during a reading sets "one more". The running reading starts it when done. Cyclic ticks during a reading are dropped, because the next tick follows anyway. The page still answers 409 to Read Now during a reading (`heavy-job-limits`); merging concerns MQTT triggers and the reading at start.

### D4: Rate history in `state.json`
Stored as a list of value and time beside the existing keys, so older versions ignore it. On load, entries in the future or above the stored previous value are dropped. Of the rest, the newest entry wins: entries that are not older than the one after them are dropped, so a damaged order cannot produce a wrong rate. Reset clears it. Only `StateStore` writes the file.

### D5: Leave reconnecting to paho
Remove the own loop. `connect_async` plus `loop_start` retries the first connection and later ones, with the existing backoff of 5 to 120 seconds. This also removes the blocking connect at start.

Paho leaves gaps that the publisher has to close:

- **Unfinished messages.** Paho sends messages with QoS 1 and 2 that were not acknowledged again after a reconnect, and it does so after `on_connect`. An old reading would overwrite the current one. Retained messages (discovery, state, health, "online", training stats) therefore use QoS 0, which paho drops with the connection. Nothing is lost, because all of them are sent again after every connect. Events, confirmation requests, "offline" and the Will keep QoS 1.
- **Current state.** The publisher remembers the last state message, also while offline, and sends it unchanged after the connect, so `last_update` stays the time of the reading. A reset forgets it.
- **Order.** The messages after a connect are sent from the event loop, like all others, so an older state cannot overtake a newer one.
- **Stopping.** `loop_stop` waits for a running name lookup or connection attempt. The service waits 2 seconds at most. A connection that such an attempt still opens is closed before it sends anything, so two clients never use the same client id.
- **Errors.** An exception in a callback, or a broker address that cannot be used, would end paho's thread for good. Callbacks are guarded, and the address is checked at start.
- **First setup.** Without a broker, or with the placeholder of the shipped config, the service starts without a connection attempt and says so in the log. Saving a broker connects at once.
- **Subscriptions.** All of them follow a changed configuration on the current connection, not only the trigger topic.

### D6: One write path for the configuration
`save_config` writes a temporary file in the same directory, syncs it and replaces the target. A symbolic link is resolved first, so the link stays. Owner, mode and extended attributes are kept. A file without write permission is refused as before, although replacing it would be possible.

The file is written in place if it cannot be replaced: it is itself a bind mount, the directory is not writable, or the new file could not get the same owner. A full disk is an error, never a reason to write in place. Writing in place:

1. Keep a synced backup, `.config.yaml.backup`, in the same directory. If this fails because the disk is full, nothing is touched.
2. Set the first byte of the target to NUL, write the rest and sync. The first byte is written last.
3. Remove the backup. After an error, the old content is written back.

A target that is empty or starts with NUL is an interrupted write: the next read restores the backup. A file edited by hand never looks like that. Only in a directory that is not writable there is no backup; an error is still undone, but a power failure during the write is not. The log says so.

A process-wide lock covers load, change and save. All routes use `update_config`, or `rewrite_config` if they build a new document from the stored one. `config_changes.change_config` runs this in a worker thread and then applies the result to the running service. A second, asynchronous lock around both steps keeps the reloads in the order of the saves. A save that has started is finished and applied even if its request is cancelled.

`reload_config` is the only way a saved config gets into the service, also for regions and model activation, so that every part sees it. It reconnects MQTT, loads the models and restarts the cyclic wait only if their own settings changed. The switch for Home Assistant publishing is not stored in the file; it stays as it is unless `homeassistant.enabled` changed. Activating the active model again still loads it, because its files can be new.

Secrets are restored and checked inside the lock. The camera address check needs a name lookup, so it runs before; inside the lock the save is refused if the address to be written is not the checked one.

The YAML editor receives a version of the file and sends it back. Another version is answered with 409, and the editor keeps its text. The version is an HMAC over content and modification time with a random key of the process. A plain hash would let a client guess a short password offline, because it knows the rest of the file. Without the modification time, saving guesses and comparing versions would do the same online. After a restart of the service an open editor has to reload. A save without a version is accepted, for scripts.

### D7: One function to load the runtime configuration
`load_runtime_config(path)` loads and resolves references. The service, all reload paths and the one-shot mode use it. Edits continue to work on the unresolved file, so references are kept.

**Only `mqtt.username` and `mqtt.password` resolve references.** These are the fields where the web UI offers them. Everywhere else `${NAME}` stays ordinary text, as today. The camera URL, topics and device names are shown in pages, logs and MQTT messages, so resolving them would let a logged-in user read any environment variable, such as `${HF_TOKEN}`.

Resolving has to respect the rules of the `secret-protection` spec:

- In the MQTT username and password, only names that start with `MQTT_` are resolved. A value that also references another name is left as it is.
- A resolved value is never shown, logged or written back to the file. That includes routes that return the running configuration: they return single sections without `mqtt`, and the MQTT page and the editor read the file.
- The `mqtt` section is copied before resolving, so an alias of it elsewhere in the file keeps the reference.
- Existing configs can use other names for the MQTT login, such as `${BROKER_PW}`. The service has never resolved them and still does not. The log and the MQTT page name the variable and the rule, like for a missing variable. The health result does not change: a refused login already shows there.
- An empty variable counts as missing for the warning, because Compose passes an unset one as empty.
- `MQTT_USERNAME` and `MQTT_PASSWORD` keep their precedence over the config. The warning then says that they are used instead.
- The notes that the service does not resolve references are removed then: in the README (Stored secrets, twice) and in the MQTT connection test (`unresolved_by_service` in `config_utils.py`).
- A file that cannot be parsed is reported with the position only, because the message of the parser quotes lines.

### D8: Limits
Request bodies: 10 MB for JSON, unchanged for the training ZIP upload, enforced while reading. Previews and scan results: 30 minutes and at most 4 entries.

- A middleware counts the bytes as the app receives them, so the limit holds without a length header and with a wrong one. A declared length above the limit is refused before anything is read.
- It applies to every route, so a new route is limited without further code. The only exception is the ZIP upload: 200 MB as before, plus 64 KB for the form around the file. So far that size was checked only after the whole body had been written to disk.
- It runs inside the login gate and the security headers. The gate answers anonymous requests without reading their body. The open pages `/login` and `/setup` keep their own limit of 16 KB.
- The answer is JSON with `message` and `detail` for `/api/*`, because the pages read either of the two, and plain text elsewhere. It replaces whatever the route makes of the aborted body.
- The rest of a refused body is discarded by the server, not stored. Closing the connection instead would show the browser a network error and hide the message.
- Previews and scan results are kept per kind and data type, so there are at most 4 in total. Their age is measured with a monotonic clock. Expired ones are dropped at the next access; what stays until then is small, because the images of a scan are sent to the page but not kept.
- Confirming an expired preview is answered with 409, as for a missing one. The page then hides the outdated result and says what to do.

### D9: Restart the cyclic loop when its settings change
Reloading the configuration compares trigger mode and interval with the running loop. If one changed, the loop is stopped, started or restarted with the new values, and a new wait begins. A reading in progress is never cancelled by this. Unchanged settings leave the loop alone, so frequent saves do not postpone readings. An interval that is not a positive number counts as absent (300 s) and is logged, because it would end the loop.

The subscription to the trigger topic follows the mode as well. Otherwise a change from `cyclic` to `mqtt` would stop the cyclic readings while no MQTT trigger arrives until the next reconnect.

### D10: No core dumps
The entrypoint sets the soft and hard core size limit to 1 byte before it starts the app. A dump of several GB would fill the disk and can contain passwords.

1 instead of 0: both prevent a core file, but the kernel ignores a limit of 0 if the host pipes dumps to a crash handler (`core_pattern` starts with `|`). For exactly 1 it skips the handler too. If the container was started with a hard limit of 0, the limit stays 0. Commands started with `docker exec` do not inherit the limit; the compose file sets it for them.

A test with kernel 6.18 confirms this. `core_pattern` belongs to the host, and the container neither changes nor checks it.

### D11: Memory limit is documented, not set
The compose file contains the limit only as a comment. The need depends on the model and resolution, from 1 GB to more than 10 GB, so any default would stop trainings that work today. Tested values are in `DOCKER.md`.

## Risks / Trade-offs

- [A manual value waits up to the fetch limit] → The UI shows that it is waiting for the running reading.
- [A literal `${...}` in an existing value is now resolved] → Unset names stay unchanged, as today in the connection test; a warning names them.
- [A restored history hides a meter replacement] → Reset clears it, as today.

## Migration Plan

No manual steps. Rollback: older versions ignore the new keys in `state.json` and `config.yaml`.
