# Design

## Context

See proposal.md for the motivation. The agent host runs a bounded loop: at most 16 model calls, 24 tool calls, 5 seconds per tool call, 8,000 characters per tool result and 30,000 characters in all. The attachment table of a document set is the access authority. Each table of a document is stored once, on the first chunk that mentions it, as a list of origin cells with offsets, spans and header flags.

## Goals / Non-Goals

**Goals:** exact answers over the whole authorized library; the same access rule as graph and passage reads; results that say what they do not cover.

**Non-Goals:** a general query language, a new store, or a semantic decision about rows.

## Decisions

### 1. Read the stored cells on demand

Rows are built from `structure.tables` for every call. Reading and sorting repeated one-page documents took about one second for 10,000 documents, inside the 5 second limit. A saved row table would be a second copy of protected content with its own refresh and deletion rules. It becomes worthwhile only when real libraries miss the limit, and the port hides the choice.

Graph facts were rejected as the source. Extraction accepts fewer rows than a table holds, and its literals are text in the document's own number format.

### 2. Layers

- `core/retrieval/domain/ports/source_table_read.py`: `SourceTableReadPort`, which yields the stored tables of authorized documents one document at a time.
- `core/assets/document_sets/adapters/duckdb/source_reader.py`: implements it next to the membership and chunk reads and reuses their two-step guard: access columns first, content only for accepted rows, and the row that carries the content is judged again.
- `core/retrieval/application/library_population.py`: resolves which documents the caller may read now.
- `core/retrieval/application/table_layout.py`: turns cells into headed rows. `table_numbers.py`: reads numbers and units. Both are pure.
- `core/retrieval/application/library_tables.py`: lists layouts, pages rows, calculates, and checks the documents behind its results again.
- `core/retrieval/agent/table_tools.py`: argument models and tool descriptions. `agent_runner.py` runs the check before delivery.

### 3. One population for counts and rows

The library is resolved again on every call. An open set contributes all its documents, a protected set only those that list the caller, and a set in an unknown access state contributes none and makes the result incomplete. A document that is in two sets under one revision counts once. Under two revisions it counts once, but its tables are not read, because neither revision can be preferred. A document without a revision counts too, but its tables are not read, because a later change could not be noticed.

The bound is 10,000 documents per library. Above it the tools return no numbers instead of numbers for an arbitrary part.

### 4. Layouts are keyed by header text

Two tables share a layout when their header names match after case and white space are ignored, so "Networth" and "Net worth" are one column. The `table_id` is a short digest of those names, which keeps it stable between calls. Tables without a flagged header row are counted and not offered, because their columns have no provable meaning. Fuzzy matching of headers was rejected: it would merge columns such as net and gross.

### 5. Numbers keep their format and unit

The decimal mark is decided per table from its unambiguous numbers. A value such as `1,234` in a table that gives no other hint is ambiguous; it is reported, never guessed. Currency signs, percent signs and unit words become the unit, and results are grouped by unit instead of being added together. Arithmetic uses `Decimal` with enough digits for numbers of up to 28 digits. Longer ones are reported as unreadable.

Rows whose first cell is a total label (`total`, `subtotal`, `grand total`) are left out of calculations and counted separately, because adding them would double the result. Labels in other languages are not recognized; the guide says so.

### 6. Complete or stated

A calculation needs every row. If the deadline is reached, it returns no value. If single documents cannot be read, it returns the value with the reason `source_unavailable`, so the answer is marked partial. Pages carry `rows_total` and `next_offset`, and the service sizes them below the result cap. `next_offset` is the last item, because the loop cuts results from the end: a page that lost rows also lost its `next_offset`, so no row can be skipped unnoticed.

The agent decides which rows belong to a kind, and code adds them up. For that, `read_table_rows` gives every row a `row_id` and `calculate_table_column` accepts a list of them. In a trial the agent chose 33 rows correctly and then added 19 of them wrongly itself. The identifier is a digest of the document, its revision and the row's position. Plain row numbers were rejected, because they shift when a document is added and would then name another row without any sign. A missing row gives no value, since a sum over the rest would look like the answer.

Choosing rows takes more steps than a sum over a column: list the tables, read each page, then calculate each total. With the earlier limits of 8 model calls and 12 tool calls most trial runs ended before the last total, so the defaults are now 16 and 24. The time limit is unchanged. The character limit stays at 30,000, because it must fit the context of a small model; it is a setting for larger ones.

No keyword filter is offered. In trials the model filtered by the category word and lost most of the matching rows, because item names often omit it.

### 7. Check before delivery

The run remembers the documents behind its table results that were ready in time. Before the answer is delivered, they must still be readable by the caller, in the same set and at the same revision. The check has the time that is left in the run; a check that does not finish counts as failed. A lost document withholds the answer. A document added meanwhile does not, because the answer describes the library when it was read. A count alone is not checked again: it contains no document content.

The check covers every result that was ready in time, also when the output limit later cut all of its rows. This can withhold an answer that did not need the lost document, which is the safe side. It also covers a set whose protection changes while its rows are read: the rows were judged by the state at the start of the call, and the check before delivery uses the new state.

The table evidence check runs before the runner hands its answer to the queue, and the result route may serve that answer for up to 900 seconds without checking source access again. This holds for passages, graph facts and tables alike. One check at the result route for all three is separate work.

The revision is the one graph and passage evidence use: it is built from the hash of the source file. A set that is written again from the same file therefore keeps its revision, although a new conversion can store other cells. Such an answer still describes the same source for the same reader. A revision of the stored projection would have to change for all evidence kinds together and is not part of this change.

## Risks / Trade-offs

- [Large documents miss the 5 second limit] → no partial number is returned and the answer says so. Measure on real libraries before adding a saved projection.
- [A total row with an unknown label is added to a sum] → the summary reports the rows used, and the guide names the limit.
- [Header text with the same words and another meaning] → every result names the documents behind it.
- [Long lists use up the character budget] → rows are grouped by document and columns can be chosen. An unfinished list is reported as such.

## Migration Plan

Nothing to migrate. The tools appear when the agent host is enabled and the document sets are stored in DuckDB. Reverting the change removes them.
