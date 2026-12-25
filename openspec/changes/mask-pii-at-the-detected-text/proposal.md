## Why

With `redaction` or `hap_redaction` on, `pii_and_hap_extract_redact` can mask the wrong characters, and the personal data stays readable. There are two causes:

- A long document is checked in parts. The positions in a part were used as positions in the whole document. Splitting also removed blank lines, which moved the positions in short documents too.
- With the `litellm` provider a language model reports the positions, and language models count characters badly. In a test with nine short texts, the name and the email address in a report of 1,300 characters stayed readable in all three runs.

## What Changes

- The parts are exact pieces of the document, and positions are moved to the place of the part in the document.
- A reported position is compared with the reported text. If they differ, the operator looks for the text in the part and masks every occurrence of it.
- If the text is not in the part, the reported position is used as before and a warning without document content is logged.

## Capabilities

### Modified Capabilities

- `backend/pii-and-hap-operator`: where the mask is placed.

## Impact

- Code: `split_text_into_chunks`, the annotator and its helper. The configuration and the output columns do not change.
- The positions in the `*_info` columns (`display_pii`) now refer to the whole document.
- Documents that were masked before this change can still hold readable data. They have to be processed again.
