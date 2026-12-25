# visual-language Specification

## Purpose

Defines the shared look, number format, wording and accessibility rules of the web UI, so that every page reads as one instrument and a colour always means something.

## Requirements

### Requirement: Colour carries information
Colour SHALL only mark the main action, links and focus, decimal places, and items to check. The normal state SHALL have no colour. Red SHALL NOT mark errors or deletion.

#### Scenario: Everything is fine
- **WHEN** the reading is accepted without findings
- **THEN** the status is shown in neutral colours and says so in words

#### Scenario: Something to check
- **WHEN** a position or class is marked with the check colour
- **THEN** text next to it says what to check

### Requirement: Light and dark are equivalent
Every page SHALL work in a light and a dark theme, follow the system setting by default, and keep a manual choice made earlier in this browser.

#### Scenario: Existing choice after the update
- **WHEN** a browser had chosen the dark theme before the update
- **THEN** the dark theme is still active afterwards

### Requirement: No third-party assets for the look
Fonts, icons and styles SHALL be served by the app itself.

#### Scenario: No internet access
- **WHEN** the browser can reach only the app
- **THEN** all pages show the intended fonts and icons

### Requirement: No mixed versions after an update
After an update, a page SHALL use the styles and scripts of the same version.

#### Scenario: Cached files
- **WHEN** a browser with cached files of the previous version opens any page
- **THEN** it loads the new styles and scripts without a manual refresh

### Requirement: Icons and wording
The UI SHALL contain no emoji. An icon without visible text SHALL have an accessible name. Buttons SHALL name their action. Positions SHALL be called D1, D2 and A1, A2 outside the config editor.

#### Scenario: Warning about a dial
- **WHEN** a finding concerns the first dial
- **THEN** the page calls it A1 and not `analog_1`

### Requirement: Number format
Meter readings SHALL be shown with their unit and one decimal place per dial, using a point as the decimal separator on all pages.

#### Scenario: Meter with four dials
- **WHEN** the reading is 12.3 m³
- **THEN** it is shown as `12.3000 m³`

### Requirement: Decimal input
Fields for decimal numbers SHALL accept a point and a comma. Invalid input SHALL be marked, explained below the field and not sent.

#### Scenario: Comma
- **WHEN** the user enters `0,0003` as the learning rate
- **THEN** it is used as 0.0003

#### Scenario: Not a number
- **WHEN** the user enters `12.3.4`
- **THEN** nothing is sent and a sentence below the field explains the problem

### Requirement: Time format
Times SHALL be shown in the browser's local time as in `24 Dec 2026, 16:13:58`, without fractions of a second. The API, MQTT and logs SHALL be unaffected.

#### Scenario: Container runs in UTC
- **WHEN** the container uses UTC and the browser another time zone
- **THEN** the page shows the time in the browser's zone

### Requirement: Accessible contrast and controls
Text SHALL have a contrast of at least 4.5:1, control borders and icons at least 3:1, in both themes. Touch targets SHALL be at least 44 px. Keyboard focus SHALL always be visible.

#### Scenario: Keyboard use
- **WHEN** the user moves through any page with the Tab key
- **THEN** every control can be reached and shows a visible focus ring

### Requirement: Motion
Only a changed roller digit SHALL move, once and briefly. With reduced motion requested, it SHALL change at once.

#### Scenario: Refresh without a change
- **WHEN** Home refreshes and the reading is the same
- **THEN** nothing moves

### Requirement: Small screens
Every page SHALL be usable at a width of 360 px without horizontal scrolling of the page.

#### Scenario: Phone
- **WHEN** Home is opened on a phone
- **THEN** all rollers of the reading are visible side by side and legible
