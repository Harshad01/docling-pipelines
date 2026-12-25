## ADDED Requirements

### Requirement: No unmasked copy after masking

When PII or HAP masking is on for a type that the operator detects, the operator SHALL write the masked text to the column that it checked and SHALL set `content` and every format column that `extract_operator` can write, except the checked column, to null for all documents it returns, also for documents without a detection. The columns and their types SHALL stay in the table. When the operator only detects, the format columns SHALL be unchanged.

#### Scenario: Masking PII

- **WHEN** `redaction` is `true`, PII is in `expected_redactions` and a document has `content_json`
- **THEN** `content` holds the masked text and `content_json` is null

#### Scenario: Other document column

- **WHEN** the operator checks `content_markdown` and masks a word there
- **THEN** `content_markdown` holds the masked text and `content` is null

#### Scenario: Detection only

- **WHEN** `redaction` and `hap_redaction` are `false`
- **THEN** `content_json` is unchanged
