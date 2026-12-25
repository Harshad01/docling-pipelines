## 1. Masking steps

- [x] 1.1 Add a helper that sets the other format columns to null and keeps their types
- [x] 1.2 Use it in `redaction` when a pattern is set
- [x] 1.3 Use it in `pii_and_hap_extract_redact` when PII or HAP masking is on
- [x] 1.4 Write the masked text to the column that was checked in `pii_and_hap_extract_redact`
- [x] 1.5 Read the document column for rows without `content_markdown`
- [x] 1.6 Keep the column types of an empty batch in `redaction`

## 2. Tests

- [x] 2.1 Both operators: copies are null, the masked column stays, detection alone changes nothing
- [x] 2.2 `redaction` followed by the `hybrid` chunker: the masked word is in no chunk, heading or table

## 3. Documentation

- [x] 3.1 Operator readmes: which columns are emptied, and that masking belongs before the chunker
