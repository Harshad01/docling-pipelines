# Proposal

## Why

The retrieval agent cannot answer questions about a whole library, such as how many documents it holds, which line item has the highest value, or which rows a table lists. Its passage search returns the best matches only, so it never sees every document, and the model does arithmetic on partial text. The document sets already store every native Docling table cell, so the exact answer is available and only needs a bounded read.

## What Changes

- `describe_library` also reports how many documents the caller may see, per document set and for the library.
- Add three tools over the native table cells stored with the document chunks:
  - `list_tables` lists the table layouts of the library with their columns, row and document counts.
  - `read_table_rows` returns the rows of one layout in pages, optionally for one document, a few columns, or sorted by a column.
  - `calculate_table_column` returns the sum, average, minimum or maximum of one column, with the winning rows for a minimum or maximum. It takes every row, or only the rows the agent chose from `read_table_rows`, such as the items of a kind. Code does the arithmetic, never the model.
- Every read covers the caller's whole authorized library or says that it does not. Document membership, revision and the caller's access are checked before any cell is read, counted, sorted or shown.
- Before delivery, the documents behind table results are checked again, and an answer whose documents were removed, replaced or revoked is withheld.
- The agent prompt states that passage search is never a complete list and names the tool to use for counts, totals, rankings and lists.

## Capabilities

### New Capabilities

- `backend/library-table-tools`: Exact document counts and bounded reads, sorting and arithmetic over the native tables of a document library, for the retrieval agent.

### Modified Capabilities

- None in the merged spec tree. The capability extends the interim agent host proposed by `add-graph-retrieval-tools`, and its tools are part of the baseline, so an evaluation with and without graph tools has them in both arms.

## Non-goals

- SQL written by the model, a keyword filter over rows, joins between tables, or any new storage, index or saved row projection.
- Deciding for every row whether it belongs to a category ("all shoes"). The tools deliver the complete rows; a budgeted yes or no per value is a separate change.
- Finding who issued or received a document, or every document of one company. That needs verified party roles from extraction.
- Tables without a header row, currency conversion, and totals across different currencies or units.
- Changes to operators, ingestion, graph storage, REST routes, response fields, the frontend, `/ui` routing, BFF routes or Redux state.

## Impact

**Layer: backend-only.** Affected code: the agent tools, prompt and run in `core/retrieval/`, one new read port, and the existing DuckDB document set reader, which gains one read method. The default limits of a run rise from 8 to 16 model calls and from 12 to 24 tool calls. No REST route, operator, Arrow schema, flow behavior, configuration key or dependency changes.

Depends on `add-graph-retrieval-tools` (agent host, access checks, membership read) and on the `structure.tables` cells that `add-docling-structure-preservation` stores with each chunk. A document set written without that structure stays searchable, and its documents are reported as unavailable to the table tools. A document set store other than DuckDB offers no table tools. Maintainers update `CHANGELOG.md` at release time.
