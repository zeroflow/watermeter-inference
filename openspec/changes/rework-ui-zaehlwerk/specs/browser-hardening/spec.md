# Spec Delta

## MODIFIED Requirements

### Requirement: Security headers on every response
Every response, including errors and refusals, SHALL forbid content type guessing, limit the referrer and carry a content security policy that restricts sources to the app and the config editor's CDN. The policy MUST NOT allow inline scripts or event handlers.

#### Scenario: Refused request
- **WHEN** an anonymous request is refused
- **THEN** the response carries the same security headers as a normal page

#### Scenario: Injected script
- **WHEN** foreign text with a script element or an event handler ends up in a page
- **THEN** the browser does not run it
