## Why

`redaction` and `pii_and_hap_extract_redact` mask only the document column. When `extract_operator` also writes the document in other formats (`additional_formats`), those columns keep the unmasked text. The `hybrid` chunker prefers `content_json` over the document column, so the masked words come back in the chunk text, the headings and the tables. From there they reach the document set, the vector index and the graph.

## What Changes

- A step that masks text sets the other format columns (`content_json`, `content_markdown`, `content_html`, `content_text`, `content_doctags`, `content_doclang`) to null for every document it returns.
- The column that the step masks itself is kept, also when it is one of these formats.
- Nothing changes for a step that only detects, or that has no pattern.

## Capabilities

### New Capabilities

- `backend/redaction-operator`: which columns the `redaction` operator masks and which it empties.

### Modified Capabilities

- `backend/pii-and-hap-operator`: the same rule when PII or HAP masking is on.

## Impact

- Code: one helper in `operator_utils.py`, used by `redaction.py` and `pii_and_hap_annotator.py`.
- Flows that mask text lose the Docling structure of their documents: no page boxes, native tables or headings on the chunks. The chunker cuts the masked document column instead.
- Documents that were stored before this change are not cleaned. They have to be processed again.
