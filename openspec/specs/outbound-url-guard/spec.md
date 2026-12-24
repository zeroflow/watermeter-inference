# outbound-url-guard Specification

## Purpose

Prevents the server from being used to reach addresses it should not contact, while cameras on a home network keep working without extra settings.

## Requirements

### Requirement: Refused address ranges
Server-side image fetches SHALL accept only HTTP and HTTPS and SHALL refuse targets that resolve to loopback, unspecified, link-local, multicast or reserved addresses, in every notation.

#### Scenario: Metadata address
- **WHEN** the owner saves a camera URL with a link-local address
- **THEN** saving is refused with a reason and no request is sent

#### Scenario: Disguised loopback
- **WHEN** a URL uses a decimal, hexadecimal, short or IPv6-mapped form of a loopback address
- **THEN** it is refused like the plain form

#### Scenario: Name with several addresses
- **WHEN** a host name resolves to an allowed and a refused address
- **THEN** it is refused

### Requirement: Home network cameras work
Private and carrier-grade NAT addresses SHALL be allowed.

#### Scenario: Camera on the LAN
- **WHEN** the camera has a private IPv4 address
- **THEN** images are fetched as before

### Requirement: Redirects are not followed
Image fetches MUST NOT follow redirects, and the error SHALL tell the owner to enter the final address.

#### Scenario: Camera redirects
- **WHEN** the camera answers with a redirect
- **THEN** the fetch fails with a message that names the redirect

### Requirement: A refused address on an existing install is visible
If an already configured camera URL is refused, the dashboard SHALL show a specific error. It SHALL be distinguishable from a camera that is temporarily unreachable.

#### Scenario: Upgrade with a refused URL
- **WHEN** an install with a loopback camera URL is updated
- **THEN** the dashboard says the camera address is not allowed and links to the setting

### Requirement: Broker tests cannot probe the host
The MQTT connection test SHALL refuse the same ranges, except when the address is the broker already saved.

#### Scenario: Local broker
- **WHEN** the saved broker is on the same host and the owner tests it
- **THEN** the test runs
