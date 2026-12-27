# architecture-choice Specification

## Purpose

Defines which architectures the Training page offers for a new model, how they are searched, and what the page says about each of them.

## Requirements

### Requirement: Suggested architectures
The Training page SHALL suggest architectures in the groups Lightweight, Medium and Heavy before anything is searched. ResNet-18 SHALL be among them and be the default. Each suggestion SHALL show its size, its time per image compared with ResNet-18, and one sentence about it.

#### Scenario: Open the list
- **WHEN** the user opens the list without typing
- **THEN** it shows the three groups, and every row has a size, a time and a sentence

#### Scenario: Add a group to a matrix
- **WHEN** the user presses "Add medium"
- **THEN** exactly the architectures of the group Medium are added

### Requirement: Every architecture is described
Every other architecture in the list SHALL show its size and, if it has relatives, its place among them by size. For common families the page SHALL also explain what the letters and numbers in the names mean.

#### Scenario: Two members of a known family
- **WHEN** the user searches for `repvgg`
- **THEN** the rows show the sizes of A0 and B0 and say what A, B and the number mean

#### Scenario: Unknown family
- **WHEN** the user finds an architecture without a text written for its family
- **THEN** its row still shows its size and its place among its relatives

### Requirement: Only known facts
Sizes SHALL be counted in the same way for all architectures, and the page SHALL say how. A time SHALL be shown only if it was measured, never derived from the size. The page SHALL NOT say how accurately an architecture reads a meter.

#### Scenario: Not measured
- **WHEN** an architecture was never measured
- **THEN** its row shows no time

### Requirement: Only architectures that can be used
The search SHALL offer only architectures that have pretrained weights and accept at least one resolution of the form. If one accepts only some of them, its row SHALL name these.

#### Scenario: Fixed image size
- **WHEN** an architecture works only at 224 px
- **THEN** its row says so

#### Scenario: No resolution fits
- **WHEN** an architecture works only at 384 px
- **THEN** the search does not list it

### Requirement: Unusual licences are named
If the pretrained weights are not under a common open licence, the row SHALL name their licence, say so if it forbids commercial use, or say that none is stated. The architecture SHALL stay selectable.

#### Scenario: Non-commercial weights
- **WHEN** the user searches for `convnextv2_tiny`
- **THEN** its row says that the weights are for non-commercial use only, and it can be chosen

### Requirement: Complete search
The search SHALL list all matches and say how many there are. After the matching suggestions, names that start with the search text SHALL come first, and small architectures before large ones. Upper case, spaces, hyphens and underscores SHALL make no difference.

#### Scenario: Many matches
- **WHEN** more than 50 names contain "resnet"
- **THEN** all of them can be reached in the list, and their number is shown

#### Scenario: Display name
- **WHEN** the user types "RepVGG A0"
- **THEN** `repvgg_a0` is found

### Requirement: The texts reach everybody
All texts of an architecture SHALL be visible in its row without hovering, also at a width of 360 px, and be part of what a screen reader reads for the row, with the name first. The number of matches, or that there are none, SHALL be announced.

#### Scenario: Phone
- **WHEN** the list is opened at a width of 360 px
- **THEN** every row shows its full text without horizontal scrolling

#### Scenario: Screen reader
- **WHEN** the user moves to a row with the arrow keys
- **THEN** the name is read first, then size, time and text

### Requirement: Missing descriptions block nothing
If the facts about the architectures are missing or unreadable, the suggestions SHALL stay available with their times and sentences, and the page SHALL say that the search is not available. Training with the default SHALL stay possible.

#### Scenario: Started outside the image
- **WHEN** the app runs without the facts that are created with the image
- **THEN** the suggestions can be chosen and the search says why it finds nothing

### Requirement: Names of existing models stay
Models trained with an architecture that is no longer suggested SHALL keep their display name.

#### Scenario: Former suggestion
- **WHEN** the model list shows a model with `mobilenetv3_small_100` and no stored display name
- **THEN** it is called "MobileNetV3 Small", as before
