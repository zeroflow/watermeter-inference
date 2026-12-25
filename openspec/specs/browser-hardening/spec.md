# browser-hardening Specification

## Purpose

Limits what other sites and injected content can do in the owner's browser, and keeps the web UI usable on networks without internet access.

## Requirements

### Requirement: Security headers on every response
Every response, including errors and refusals, SHALL forbid content type guessing, limit the referrer and carry a content security policy that restricts sources to the app and the config editor's CDN. The policy MUST NOT allow inline scripts or event handlers.

#### Scenario: Refused request
- **WHEN** an anonymous request is refused
- **THEN** the response carries the same security headers as a normal page

#### Scenario: Injected script
- **WHEN** foreign text with a script element or an event handler ends up in a page
- **THEN** the browser does not run it

### Requirement: Framing is refused by default
Other sites MUST NOT be able to embed the UI in a frame unless the operator lists their origin in the configuration.

#### Scenario: Embedding in Home Assistant
- **WHEN** the operator lists the Home Assistant origin as an allowed frame ancestor
- **THEN** Home Assistant can show the dashboard in a frame and other sites cannot

### Requirement: The dashboard works offline
The dashboard and all core pages SHALL work when the browser has no internet access.

#### Scenario: LAN without internet
- **WHEN** the browser can reach only the app
- **THEN** the dashboard loads and refreshes its values

### Requirement: The config editor works offline
If the code editor cannot be loaded, the config page SHALL offer a plain text field with the same load, validate and save functions.

#### Scenario: Editor CDN blocked
- **WHEN** the CDN is unreachable
- **THEN** the owner can still edit and save the configuration
