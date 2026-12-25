# Spec Delta

## MODIFIED Requirements

### Requirement: Logout
The owner SHALL be able to log out on the Account page, which SHALL be linked from every page. The UI SHALL state that changing the password is the way to end sessions on other devices.

#### Scenario: Logout
- **WHEN** the owner presses Logout
- **THEN** the browser's session ends and the login page appears

#### Scenario: From any page
- **WHEN** the owner is on any page of the UI
- **THEN** the Account page can be opened with one action
