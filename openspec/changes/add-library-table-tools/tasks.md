# Tasks

## 1. Authorized population and counts

- [x] 1.1 [backend] Resolve the documents a caller may read in a library, with per-set counts, the 10,000 document bound and reasons; verify with unit tests for shared documents, conflicting revisions, protected, unknown and unreadable sets, an empty library and the bound (2h).
- [x] 1.2 [backend] Report the counts in `describe_library`; verify with tool tests that denied documents are not revealed and that a run without a source reader keeps today's output (1h).

## 2. Native table reads

- [x] 2.1 [backend] Add the table read port and implement it in the DuckDB document set reader in batches, with the two-step access guard and the deadline; verify against a real DuckDB file for inline and file-stored chunks, missing structure, malformed rows, duplicated IDs, revocation between the two reads and expiry (2h).
- [x] 2.2 [backend] Build headed rows from cells: spans, stacked, blank and repeated header names, section rows, total rows and tables without headers; verify with unit tests for each case (2h).
- [x] 2.3 [backend] Read numbers and units with a decimal mark decided per table; verify with a parametrized test of grouped, comma, point, currency, percent, negative, ambiguous and malformed values (1h).

## 3. Table tools

- [x] 3.1 [backend] List layouts, page and sort rows, and calculate per unit; verify complete paging without gaps or repeats, ties, both sort orders, unknown names and incomplete reads (2h).
- [x] 3.2 [backend] Add the three tools with strict arguments, make their documents citable and check them before delivery; verify with agent run tests for a kept and a removed citation, a revoked document, an added document and an expired check (2h).
- [x] 3.3 [backend] Wire the reader into both arms and leave the tools out for other document set stores; verify with wiring tests (1h).
- [x] 3.4 [backend] Update the agent prompt and add a tool guide with arguments, results and limits; verify that the guide names every tool and argument and that its links resolve (1h).

## 4. Acceptance

- [x] 4.1 [backend] Add an integration test over a real DuckDB library with several invoices of one seller, two header spellings, a tie, a denied document and a prose document; verify count, maximum, sum per unit and a complete paged read against known values (2h).
- [ ] 4.2 [backend] Ask a live model count, highest value, total, one-document and prose questions over a real library, three times each; record the answers beside the known values and any wrong answer (1h).
  Recorded on 20 invoices: count 3/3, highest 3/3, average 3/3, total 9/9 after the note on sums, all items of a kind 2/3 (one item missed). The seller of an invoice found by one of its items was not answered (0/3), because no tool reads the rest of a document. Open: a library with prose documents.
- [x] 4.3 [backend] Run the unit tests, scoped lint and type checks and `openspec validate add-library-table-tools --strict`; verify all pass and record skipped external services (1h).

## 5. Calculations over chosen rows

- [x] 5.1 [backend] Give every row a `row_id`, let `calculate_table_column` take a list of them, and tell the agent to add numbers only with the tool; verify with unit tests for a chosen sum, a repeated, unknown and outdated identifier, a total row and another sort order (2h).
- [x] 5.2 [backend] Raise the default limits to 16 model calls and 24 tool calls and document how to choose the character limit; verify with the settings tests (1h).
- [ ] 5.3 [backend] Ask a live model for the count and total of two kinds of items over a real library, three times, and record the answers beside the known values (1h).

## Workflow follow-up

- Archive only after code acceptance, together with or after `add-graph-retrieval-tools`.
