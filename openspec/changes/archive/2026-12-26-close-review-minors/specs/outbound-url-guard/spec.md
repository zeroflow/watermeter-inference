## ADDED Requirements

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
