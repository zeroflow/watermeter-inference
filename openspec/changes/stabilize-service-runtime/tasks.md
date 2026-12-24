# Tasks

## 1. Reading loop

- [x] 1.1 Reset and manual value through the lock (D1); verify tests that reset over HTTP and MQTT during a blocked reading
- [x] 1.2 Fetch time limit with `images.max_fetch_seconds` (D2); verify with a test server that sends one byte per second, for whole and separate images
- [x] 1.3 Merge triggers (D3); verify 20 triggers during a reading lead to one more
- [x] 1.4 Persist the rate history (D4, BL-28); verify round trip, old state file, damaged entries, reset, and that a new state file loads in the previous version
- [x] 1.5 Apply changed trigger settings at once (D9, BL-93); verify tests for a new interval, each change of mode, unchanged settings, and a change during a reading

## 2. MQTT connection

- [ ] 2.1 Remove the own reconnect loop and connect asynchronously (D5); verify against a throwaway broker: offline at start, restart, rapid flapping, with one connection at a time
- [ ] 2.2 Verify that availability and discovery from `show-reading-health` are sent again after every reconnect

## 3. Configuration

- [x] 3.1 Atomic save and lock (D6); verify tests for a failing write, a symbolic link, a file bind mount and 20 parallel changes, plus the comment regression tests
- [x] 3.2 Move all routes to `update_config`; verify a test that finds no other writer in the package
- [x] 3.3 Detect stale editor content; verify in a browser with two tabs
- [x] 3.4 `load_runtime_config` in all load paths (D7); verify tests for start, every reload path, one-shot and a missing variable, and that the file keeps the reference
- [x] 3.5 Document references and the missing-variable warning in the README; verify the example works

## 4. Limits

- [ ] 4.1 Limit request bodies (D8); verify 413 with and without a length header, and that a normal ZIP upload still works
- [ ] 4.2 Expire previews and scan results; verify with a fixed clock

## 5. Container

- [ ] 5.1 Health check in the Dockerfile and log limits in the compose file (BL-61, BL-63); verify with `docker run` and `docker inspect`
- [ ] 5.2 Measure training memory, document a limit (BL-58) and test running out of memory on a throwaway instance; verify readings continue after the restart
- [ ] 5.3 Restart policy in `debug.sh --detach`; verify with `docker inspect`
- [ ] 5.4 Disable core dumps in the entrypoint (D10, BL-87); verify that the app process has the limit and that a forced crash leaves no dump

## 6. Integration check

- [ ] 6.1 Run unit, regression and integration tests and `ruff`; verify all pass
- [ ] 6.2 Let a throwaway instance read the test image every 10 seconds for an hour while camera and broker are interrupted; verify no missed cycles beyond the interruptions and stable memory
