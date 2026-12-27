# Design

## D1 Skipping MQTT uses the settings that exist

*Skip MQTT* saves `trigger.mode: cyclic` and `homeassistant.enabled: false` through the route of the step. The stored interval stays (default 300 s). A new setting "skipped" would be a second truth beside these two, and the service would have to know it.

- Without a broker, `mqtt` as the start of a reading means that no reading ever starts. So the mode has to change.
- Publishing is switched off, so that a missing broker is no fault and Home says that nothing is sent.
- The button is shown only while the step is open: no broker is stored, and the app does not already read by itself. In the first setup it is also shown with `cyclic`, because the step has to end there too. An install that never opens the step is not touched.
- If something was typed into the broker field, the step asks before it is dropped.
- Setting it up later: select *Change* in the same step. The step says so after skipping.

## D2 One place that changes the value

`meter-value.js` holds the suggestion texts, the question with both values and the only call of `/api/set-value` in the web UI. Home and the Config page use it. The service method stays the only way to change the state.

## D3 What the field starts with

`reading_view.py` decides, so that Home, the Config page and the API agree: the last reading if it is complete and was rejected, otherwise the stored value, otherwise nothing. A waiting reading is not suggested, because it is still being checked.

With a start model the suggestion is often wrong. Therefore:

- the dialog shows the images with the recognised value below each, and asks to compare every digit;
- focus starts on the heading, not on a button that a second Enter would press;
- a warning stands between the images and the field.

A second question with the old and the new value was built first. The maintainer found it needless in the repeated test: opening the dialog and saving is the confirmation. It had not helped either, a wrong prefilled digit passed it. On the Config page the question stays, because there the field is open all the time.

Alternative: leave the field empty with a start model. Rejected: the maintainer asked for a prefilled field, and correcting one digit is easier than typing seven.

## D4 The dialog is outside the refreshed part

Home replaces `#reading` every few seconds. The dialog stands beside it, so text and focus are not touched. Its content is fixed when it opens; a newer reading does not change it. An update of the app reloads the page only after the dialog was closed. Open details and the scroll position are kept over a refresh.

## D5 One sentence, one button

`Status` gets a `button` and `details`. The leading item of a rejection has the title "The camera reads X, but Y is stored". A health problem that only says the same (`rejected_repeatedly`, `reading_too_old`) gives the status its fault colour, but not its text; its duration goes to the details. The order of the states does not change.

- The button is the main action only if entering the value can solve the problem. If a start model is doubted, or another fault leads, it is a quiet button, and *Read now* stays the main action if the status has none.
- Findings about positions are listed in the details while no reading counts. After an accepted reading they stay in the status, because then they say how far the value can be trusted.
- The same advice is given once.

## D6 Start of the wait

The state keeps the moment when the setup became complete or when readings by a fixed interval were switched on, on the monotonic clock. Without an accepted reading the wait counts from there, and so does the grace period. If the setup was complete at the start, it counts from the start as before. Saving another setting does not restart it.

Not stored: after a restart the wait counts from the restart, as before.

## Risks

- **A wrong value is confirmed without looking.** The images, the warning and the texts of D3 lower the risk. It cannot be excluded.
- **Somebody skips MQTT who wanted Home Assistant.** Home says after every accepted reading that sending is switched off, and the step says how to change it.
