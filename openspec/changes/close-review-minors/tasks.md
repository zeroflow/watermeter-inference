# Tasks

Containers use names starting with `hold-`, ports 8003 to 8005 and their own image tag.

## 1. Log lines (S-m3, D1)

- [x] 1.1 Bring back `ce64a08`; escape the client address too; look at every log line that an anonymous request can cause

## 2. File mode (S-m4, D2)

- [x] 2.1 `docker-init.sh` and `config_store.py`; verify the modes of the file and its copies, access lists, another owner, file systems without modes, and a bind mount of the file
- [x] 2.2 Throwaway container with another `PUID`/`PGID`: first start, save, restart, old file with 0644, mode 0640
- [x] 2.3 README: rule and upgrade note

## 3. Checked address (S-m6, D3)

- [x] 3.1 Connect to the checked address; verify with local servers: one lookup, Host header, port, login, IPv6, several addresses, certificate, redirect, proxy variables
- [x] 3.2 The same for the MQTT test
- [x] 3.3 README: one lookup, proxy

## 4. Size of an answer (S-m7, D4)

- [x] 4.1 Read in pieces with a limit; verify missing, wrong and too large `Content-Length`, chunked and compressed answers
- [x] 4.2 Reason on Home for both ways to fetch, in the wizard and for the reload; README

## 5. Check of the whole

- [x] 5.1 Tests of the review for these four findings pass
- [x] 5.2 Unit and regression tests with both package sets, ruff, `openspec validate --all --strict`
- [x] 5.3 Report: the four findings with their commits
