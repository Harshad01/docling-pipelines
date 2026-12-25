## ADDED Requirements

### Requirement: Masks cover the detected text

When masking is on, the operator SHALL place the mask on the detected text in the document, also when the document is checked in several parts. Masking SHALL NOT change the length of the document.

#### Scenario: Personal data in a later part
- **WHEN** a document is longer than `max_chunk_size_kb` and an email address stands in its last part
- **THEN** the email address is masked and the text before it is unchanged

#### Scenario: Extra blank lines
- **WHEN** a document has several blank lines between two paragraphs and an email address in the second one
- **THEN** exactly the characters of the email address are masked

### Requirement: Reported positions are checked

When a detection reports a text and that text does not stand at the reported position, the operator SHALL search the text in the checked part, ignoring case and differences in white space, and SHALL mask every occurrence. When the text is not found, the operator SHALL use the reported position and SHALL log a warning that holds no document content.

#### Scenario: Wrong position from a language model
- **WHEN** a detection reports the text "Maria Rossi" with a position that points to other text
- **THEN** every "Maria Rossi" in the checked part is masked and the text at the reported position is unchanged

#### Scenario: Overlapping detections with wrong positions
- **WHEN** a name and an email address that holds this name are both reported with wrong positions
- **THEN** both are masked completely

#### Scenario: Reported text is not in the document
- **WHEN** a detection reports a text that the checked part does not hold
- **THEN** the reported position is masked, limited to the part, and a warning without the text is logged
