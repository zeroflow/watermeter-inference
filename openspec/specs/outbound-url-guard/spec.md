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

### Requirement: Connections go to the checked address
An image fetch and the test of a broker that is not saved SHALL look up a host name once and connect only to the addresses that were checked. The `Host` header and the certificate check SHALL use the name from the URL. If a name has several addresses, the next one SHALL be tried when no connection can be made. A proxy from the environment MUST NOT be used.

#### Scenario: Name changes after the check
- **WHEN** a host name resolves to an allowed address during the check and to a refused one afterwards
- **THEN** the connection goes to the allowed address

#### Scenario: Camera with HTTPS
- **WHEN** the camera is fetched over HTTPS by its name
- **THEN** a certificate for the name is accepted, and one for another name is refused

#### Scenario: First address does not answer
- **WHEN** a camera name has two allowed addresses and only the second answers
- **THEN** the image is fetched from the second

### Requirement: Size of an answer is limited
An image fetch SHALL stop reading an answer after 32 MB, whatever length the answer states. A larger answer SHALL be a failed fetch with a reason in plain words. The last value SHALL stay.

#### Scenario: Endless answer
- **WHEN** the camera sends more than 32 MB without a stated length
- **THEN** the reading fails, Home says that the answer of the camera is too large, and the next reading runs as usual
