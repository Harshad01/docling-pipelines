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

When a detection reports a text and that text does not stand at the reported position, the operator SHALL search the text in the checked part, ignoring case, accent encoding and differences in white space, and SHALL mask every occurrence, also overlapping ones. When the text is not found, the operator SHALL use the reported position and SHALL log a warning that holds no document content.

#### Scenario: Wrong position from a language model
- **WHEN** a detection reports the text "Maria Rossi" with a position that points to other text
- **THEN** every "Maria Rossi" in the checked part is masked and the text at the reported position is unchanged

#### Scenario: Overlapping detections with wrong positions
- **WHEN** a name and an email address that holds this name are both reported with wrong positions
- **THEN** both are masked completely

#### Scenario: Detection without a position
- **WHEN** a detection reports a text of the document and `null` as its position
- **THEN** every occurrence of the text is masked

#### Scenario: Reported text is not in the document
- **WHEN** a detection reports a text that the checked part does not hold
- **THEN** the reported position is masked, limited to the part, and a warning without the text is logged

### Requirement: A detection that cannot be placed fails the document

When masking is on and a detection has neither a text that is found nor a position inside the checked part, the operator SHALL report the document as failed and SHALL NOT pass it on. When the operator only detects, it SHALL count the detection.

#### Scenario: Neither text nor position
- **WHEN** masking is on, and a detection reports a text that the document does not hold and `null`, an empty range or a range behind the end as its position
- **THEN** the document is reported as failed and is not in the output
