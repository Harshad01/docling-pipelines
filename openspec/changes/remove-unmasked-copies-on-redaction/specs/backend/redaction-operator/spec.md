## ADDED Requirements

### Requirement: No unmasked copy after redaction

When the `redaction` operator has a pattern, it SHALL set every other format column that `extract_operator` can write (`content_json`, `content_markdown`, `content_html`, `content_text`, `content_doctags`, `content_doclang`) to null for all documents it returns, also for documents without a match. When it masks another column than `content`, it SHALL write the masked text to `content` too. The column that it masks SHALL be kept. The columns and their types SHALL stay in the table.

#### Scenario: Chunks of a redacted document

- **WHEN** a document has `content_json`, a word in its heading and text is redacted, and the `hybrid` chunker runs next
- **THEN** the word is in no chunk text, heading or table, and `structure` is null

#### Scenario: Word only in a page header

- **WHEN** a word to redact stands only in `content_json`, and not in the document column
- **THEN** `content_json` is null

#### Scenario: Masked column is a format column

- **WHEN** the operator is configured to mask `content_markdown`
- **THEN** `content_markdown` and `content` hold the masked text and the other format columns are null

#### Scenario: Language detection after redaction

- **WHEN** a document had `content_markdown` before redaction and `lang_detect` runs next
- **THEN** it reads the masked document column

#### Scenario: Empty batch

- **WHEN** a batch has no documents
- **THEN** its columns have the same types as those of a batch with documents

#### Scenario: No pattern

- **WHEN** the operator has no pattern
- **THEN** all format columns are unchanged
