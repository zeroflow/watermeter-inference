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
- **Subscriptions.** All of them follow a changed configuration on the current connection, not only the trigger topic.

### D6: One write path for the configuration
`save_config` writes a temporary file in the same directory, syncs it and replaces the target. A symbolic link is resolved first, so the link stays. If the file itself is a bind mount and cannot be replaced, it writes in place after keeping a backup copy. A process-wide lock covers load, change and save; all routes use `update_config`.

The YAML editor receives a hash of the file and sends it back, which detects stale content.

### D7: One function to load the runtime configuration
`load_runtime_config(path)` loads and resolves references. The service, all reload paths and the one-shot mode use it. Edits continue to work on the unresolved file, so references are kept.

Resolving has to respect the rules of the `secret-protection` spec:

- In the MQTT username and password, only names that start with `MQTT_` are resolved.
- A resolved value is never shown, logged or written back to the file. That includes routes that return the running configuration.
- Existing configs can use other names for the MQTT login, such as `${BROKER_PW}`. The service has never resolved them and still does not. The log and the MQTT page name the variable and the rule, like for a missing variable. The health result does not change: a refused login already shows there.
- `MQTT_USERNAME` and `MQTT_PASSWORD` keep their precedence over the config.
- The notes that the service does not resolve references are removed then: in the README (Stored secrets, twice) and in the MQTT connection test (`unresolved_by_service` in `config_utils.py`).

### D8: Limits
Request bodies: 10 MB for JSON, unchanged for the training ZIP upload, enforced while reading. Previews and scan results: 30 minutes and at most 4 entries.

### D9: Restart the cyclic loop when its settings change
Reloading the configuration compares trigger mode and interval with the running loop. If one changed, the loop is stopped, started or restarted with the new values, and a new wait begins. A reading in progress is never cancelled by this. Unchanged settings leave the loop alone, so frequent saves do not postpone readings. An interval that is not a positive number counts as absent (300 s) and is logged, because it would end the loop.

The subscription to the trigger topic follows the mode as well. Otherwise a change from `cyclic` to `mqtt` would stop the cyclic readings while no MQTT trigger arrives until the next reconnect.

### D10: No core dumps
The entrypoint sets the core size limit to 0 before it starts the app. A dump of several GB would fill the disk and can contain passwords.

## Risks / Trade-offs

- [A manual value waits up to the fetch limit] → The UI shows that it is waiting for the running reading.
- [A literal `${...}` in an existing value is now resolved] → Unset names stay unchanged, as today in the connection test; a warning names them.
- [A restored history hides a meter replacement] → Reset clears it, as today.

## Migration Plan

No manual steps. Rollback: older versions ignore the new keys in `state.json` and `config.yaml`.
