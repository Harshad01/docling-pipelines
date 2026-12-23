# Proposal

## Why

Extraction writes a card for every document with its kind, title and a one-sentence summary, but nothing reads it. The retrieval agent sees a library only as a name and a document count, so it cannot tell what kinds of documents are inside or pick the right one before it searches.

## What Changes

- `describe_library` also reports which kinds of documents each document set holds and how many of each, counted over the documents the caller may read.
- Add one agent tool, `list_documents`. It returns the documents of the library in pages, with name, kind, title and summary, and can narrow them by kind or by words.
- The overview is built for the calling user on every call. It is not stored: it shows what the caller may read at the time of the call.
- Card text is generated text. The agent uses it to choose documents and never as proof: a citation needs a passage, a table row or a graph fact.
- The stored `summary` of a document set's data card stays a field that people write. It is still shown next to the overview when it is set.

## Capabilities

### New Capabilities

- `backend/library-document-cards`: Per-caller overview of a document library and a bounded document list for the retrieval agent, read from the stored document cards.

### Modified Capabilities

- None in the merged spec tree. The capability extends `describe_library` of the pending agent host and reuses the access and delivery rules of the pending `backend/library-table-tools`.

## Non-goals

- Writing a generated summary into the document set's data card, or changing who may edit that card.
- Semantic search over card text, a new index, or new embeddings.
- Limiting `vector_search` to chosen documents. That needs a document ID that every vector index can filter on, and is separate work.
- Changing how cards are built. Better cards come from better accepted facts, which the extraction change covers.
- Lists of parties or date ranges across a library. They need verified party roles and normalized dates from extraction.
- New REST routes or response fields, the frontend, `/ui` routing, BFF routes or Redux state.

## Impact

**Layer: backend-only.** Affected code: the agent tools and prompt in `core/retrieval/`, one read port, and the DuckDB document set reader, which gains one read method for the card column. The result route allows one more tool name in its trace; its fields stay the same. No operator, Arrow schema, flow behavior, storage format, configuration key or dependency changes. Existing document sets work without a new flow run.

Depends on `add-library-table-tools` (document population, access checks, check before delivery) and on the `kg_document_card` column that `add-kg-extract-operator` produces and the `document_set` operator stores. A document without a card is still listed by name.
