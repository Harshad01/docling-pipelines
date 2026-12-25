## Context

`extract_operator` can write one document in several formats. The redaction steps know only the document column. The chunker reads `content_json` first, so a copy that nobody masked wins over the masked text.

## Goals / Non-Goals

**Goals:** after a masking step, no format column holds text that the step did not mask.

**Non-Goals:** changing entities that were extracted before the masking step, because the flow asked for these values by name; masking inside the Docling JSON; cleaning stored documents; masking chunks when the step stands after the chunker.

## Decisions

**Empty the copies in the masking step, not in the chunker.** The document set stores the copies too, and other readers use them. A check in the chunker would protect only the chunks.

**Empty them for every document, not only for those with a match.** The copies hold text that the document column does not have, for example page headers. The step never looked at it, so "no match" says nothing about the copies.

**Null instead of removing the column.** The chunker derives a fixed output type from the column, so batches with and without masking still combine. It already treats null as "no structure" and cuts the document column.

**Do not mask inside the JSON.** Detections are positions in the document column. They cannot be mapped to the JSON safely: a name can be split over two elements, and tables repeat their text.

## Risks / Trade-offs

- Masked documents have no page numbers or native tables. This is the price for not storing unchecked text. Masking the JSON itself could bring them back later.
- A step after the chunker still leaves the chunks unmasked. The guides say to put it before the chunker.
