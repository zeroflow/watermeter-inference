# Proposal

## Why

The usability review found that a new user is misled in three places. The shipped digit model reads about half of the digits wrong and repeats its mistakes, so three agreeing readings accepted 88.3330 for a meter at 33.333, with the problem sensor off (U1, blocker). The MQTT test reports success with a wrong password (U2). And the advice for a repeated misreading sends the user in circles (U3).

## What Changes

- While the active digit model is a shipped start model, readings cannot give the first value. It has to be entered by hand. Then the normal rules apply. With an own model nothing changes.
- Home, "Setup is complete" and the model list on the Training page say calmly that a start model is active, what it is for, and what comes next. This is a note, not a problem.
- The MQTT test waits for the answer of the broker to the login and names a refusal in plain words.
- Home and the MQTT step show why the last connection failed, without user name or password.
- The advice for a digit that does not fit the last value names the recognition as a possible cause, and labelling and training as the way out. It no longer promises that entering the value ends it.

No new settings. Stored values stay, and an install with a stored value gets no new problem. An install on a start model **without** a stored value now needs the value entered once: after a reset, after a lost value, and after every start if `persistence.enabled` is `false`. The README gets an upgrade note.

## Capabilities

### New Capabilities

- `mqtt-connection`: what the connection test proves, and how a failed connection is explained.

### Modified Capabilities

- `reading-value`: the first value does not come from a start model.
- `home-reading`: note about active start models; advice for a repeated misreading.
- `admin-pages`: start models are marked in the setup and in the model list.

## Assumptions

- **`publish-correct-readings` is archived first.** It adds `reading-value` with the requirement that is modified here.
- **There was only one pair of start models.** Verified: `git log --all -- pretrained` shows a single commit. Images before it shipped models that were never in the repository, or none.
- **Copied start models are byte-identical.** Verified in `docker-init.sh`: it uses `cp`, and it never replaces an existing model.
- **The app speaks MQTT 3.1.1 without TLS.** Verified in `mqtt_publisher.py`: no protocol and no TLS setting.
- **Brokers answer a refused login with a code.** Verified with Mosquitto 2 during the review. Other brokers can close the connection instead; that is reported too.

## Out of Scope

- Replacing or publishing a model, and the default of `arrows_mode`.
- A rule against dial start models: they get the note, but the first value depends on the digit model only.
- Stricter rules after the first value (see the risks in design.md).
- The minor findings U4 to U19, among them the system wording for an unreachable broker in the test (U12).
- The one-shot mode.

## Impact

- Code: new `start_models.py` and `mqtt_login.py`; `plausibility.py`, `health.py`, `reading_view.py`, `mqtt_publisher.py`, `watermeter_service.py` (wiring only), `routes/{mqtt,models,pages}.py`, templates, `mqtt-config.js`, `training.js`.
- API: `/api/models` marks start models, `/api/mqtt/config` tells the state of the connection. Both only add fields.
- MQTT: no new entities, topics or reasons.
- Docs: README.
