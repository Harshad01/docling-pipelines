# Retrieval Table Tools Guide

This guide explains how the retrieval agent counts and lists documents and reads the tables inside them. It covers what
each tool returns, how numbers are read, who can see which rows, and what makes a result incomplete.

## Table of Contents

- [Overview](#overview)
- [Availability](#availability)
- [Access](#access)
- [Tool contracts](#tool-contracts)
  - [Document counts and kinds](#document-counts-and-kinds)
  - [list_documents](#list_documents)
  - [list_tables](#list_tables)
  - [read_table_rows](#read_table_rows)
  - [calculate_table_column](#calculate_table_column)
- [How tables and numbers are read](#how-tables-and-numbers-are-read)
- [Completeness](#completeness)
- [Check before delivery](#check-before-delivery)
- [Limits](#limits)
- [Related documentation](#related-documentation)

---

## Overview

`vector_search` returns the best matching passages. It cannot prove a count, a total or a highest value, because the
answer may be in a passage that it did not return. The table tools read every table in the documents that the caller may
read, so they can answer such questions exactly:

| Question | Tool |
| --- | --- |
| How many documents are there, and of which kinds? | `describe_library` |
| Which documents are there? Which one is the clinic lease? | `list_documents` |
| Which item has the highest gross value? | `calculate_table_column` with `maximum` |
| What is the total net worth? | `calculate_table_column` with `sum` |
| List all shoes. | `read_table_rows`, page by page |
| What do all shoes cost together? | `read_table_rows`, then `calculate_table_column` with the `row_ids` of the shoes |

The tools read the table cells that the chunker stores with each document (`structure.tables`). Nothing is indexed or
copied, so a change of the document set shows up in the next call.

---

## Availability

The tools are part of the retrieval agent, with and without graph tools. They need no setting of their own.

- The document sets must be stored in DuckDB. With another store the agent runs without counts, document list and table tools. Graph
  tools need DuckDB themselves: with `graph_tools: true` and another store the agent stays off.
- Documents must be chunked with native structure. A document that was stored without it is reported as
  `source_unavailable`. Run its flow again to add the structure.
- Kinds, titles and summaries come from the card that `kg_extract` writes for each document. A document without a card
  is counted and listed by name.

---

## Access

Membership, revision and access are resolved for the calling user on every call, before any cell or card is read:

| Set ACL state | Rows the caller gets |
| --- | --- |
| `unprotected` | Rows of every document. |
| `protected` | Rows of documents whose current `allowed_users` list names the caller. |
| `unknown` | None. The result is incomplete with `unavailable`. |

Documents that the caller may not read are never counted or mentioned. A document that is in two sets under the same
revision is used once. If the two sets hold different revisions, it counts once, but its tables are not read.

---

## Tool contracts

Every result has `items`, `incomplete` and `reasons`. The first item is a summary.

### Document counts and kinds

`describe_library` reports `library_document_count`, which counts each document once, then one item per document set with
its `document_count`, and at the end one item per set with its kinds. A value is `null` when it is not known. When the
result is too long, the kinds are cut first.

| Field | Meaning |
| --- | --- |
| `document_count` | Documents of the set that the caller may read. |
| `kinds` | Up to 20 kinds, each with its number of `documents`, the most frequent first. |
| `kinds_left_out` | Kinds that are not listed. Fewer than 20 are listed when a library has many sets. |
| `documents_without_kind` | Documents without a card, or with a card that has no kind. |

Kinds that differ only in case or white space are one kind. The `summary` and `purpose` that people write for a document
set are shown unchanged in the item of the set. Nothing is written back to the document set.

### `list_documents`

| Argument | Type | Required | Description |
| --- | --- | --- | --- |
| `kind` | string | No | Return only documents of this kind. |
| `words` | string | No | Return only documents with all of these words in their name, kind, title or summary. |
| `offset` | integer | No | Where to start. Default `0`. |

The summary holds `documents_total` and `offset`. The total is `null` when some documents could not be read. Each item
after it is a document with `document_id`, `document_set_id`, `document_name`, `kind`, `title` and `summary`, ordered by
name. A page has up to 20 documents, or fewer when the result would be too long. The last item holds `next_offset`.

Words are matched against names and cards, not against the text of the documents. When nothing matches, the word can
still occur in a document.

A card is generated text. The agent uses it to choose documents and never as proof: a citation of a document that was
seen only in this list is removed, and the status is `partial`.

### `list_tables`

Takes no arguments. Tables whose headers have the same words form one layout, for example all invoice line tables of a
library. Case and white space are ignored, so "Networth" and "Net worth" are the same column.

The summary holds `layouts_total` and `tables_without_header`. Each other item is a layout with its `table_id`,
`columns`, `tables`, `rows` and `documents`.

### `read_table_rows`

| Argument | Type | Required | Description |
| --- | --- | --- | --- |
| `table_id` | string | Yes | A `table_id` from `list_tables`. |
| `columns` | list of strings | No | Return only these columns. Fewer columns fit more rows on a page. |
| `sort_by` | string | No | Sort all rows by this column. |
| `descending` | boolean | No | Largest or last value first. Default `false`. |
| `document_id` | string | No | Return only rows of this document. |
| `offset` | integer | No | Where to start. Default `0`. |

The summary holds `columns`, `rows_total` and `offset`. The items after it hold the `rows` of one document each, with its
`document_id` and `document_name`. Values are returned as written, with white space collapsed to single spaces.

`rows` maps the `row_id` of each row to its values. The same row has the same `row_id` in every call, whatever the sort
order, columns or document, until its document changes.

The last item holds `next_offset`, which is `null` after the last row. A page without `next_offset` was cut because the
run had too little room left. Go on at `offset` plus the number of rows received.

A column is sorted by number when more than half of its filled cells are numbers, and by text otherwise. `sorted_as`
tells which. Rows without a value come last.

There is no keyword filter. A row such as "Nike Air Max 42" is a shoe without containing the word, so the agent reads
the rows and decides from their text.

### `calculate_table_column`

| Argument | Type | Required | Description |
| --- | --- | --- | --- |
| `table_id` | string | Yes | A `table_id` from `list_tables`. |
| `column` | string | Yes | The column that holds the numbers. |
| `operation` | string | Yes | `sum`, `average`, `minimum` or `maximum`. |
| `document_id` | string | No | Use only rows of this document. |
| `row_ids` | list of strings | No | Use only these rows, at most 500. Each value is a `row_id` from `read_table_rows`. |

With `row_ids` the agent picks the rows, for example all shoes, and the tool does the arithmetic. If one of the rows does
not exist or its document has changed since it was read, there is no value. The result then holds the note
`row_not_found` and up to 5 of the missing identifiers under `row_ids_not_found`.

There is one result per currency or unit with `unit`, `value`, `rows` and `documents`. Values in different units are
never added together. An average is rounded to two decimals more than its numbers have; all other values are exact.

A minimum or maximum is followed by the rows that hold it, at most 10, with `tied_rows` as their full number.

Documents often repeat the sum of their lines in a summary table. Every calculated value therefore carries a note that
results of different tables must not be added or compared.

The summary accounts for every row: `rows_used`, `rows_without_number`, `unreadable_numbers` with some
`unreadable_examples`, and `total_rows_left_out`.

---

## How tables and numbers are read

- **Headers:** stacked headers are joined, for example "2024 / Q1". A blank header is named by its position, and a
  repeated one gets a number, for example "Price (2)".
- **Merged cells:** the value counts in every row and column that the cell covers.
- **Decimal mark:** `32 494,00`, `1.234,50` and `1,234.50` are read without a setting. A number such as `1,234` can mean
  two values. It is read only when other numbers in the same table show the format. Otherwise it is listed in
  `unreadable_examples` and not used.
- **Long numbers:** a number with more than 28 digits is handled as unreadable.
- **Units:** a currency sign, a percent sign or a short word next to the number is its unit.
- **Total rows:** a row that starts with "Total", "Subtotal" or "Grand total" is left out of calculations. Labels in
  other languages are not recognized, so such a row is used like any other.

---

## Completeness

| Reason | Meaning | Result |
| --- | --- | --- |
| `source_unavailable` | Some documents or numbers could not be read. | Covers the rest. |
| `unavailable` | A document set could not be read, or its access state is unknown. | Covers the other sets. |
| `result_limit` | There are more layouts or units than one result may hold. | Holds the largest ones. |
| `output_limit` | The run has little room left for tool results. | Items at the end were cut. |
| `candidate_limit` | The library holds more than 10,000 documents. | No rows and no values. |
| `deadline` | The time limit was reached. | No rows and no values. |

A name that does not exist gives the note `table_not_found` or `column_not_found`. Names that the caller may not see get
the same note. Any incomplete result makes the status of the run `partial`.

---

## Check before delivery

The answer may cite the documents that a table tool returned. Before the answer is delivered, every document behind a
table result and every document that `list_documents` showed must still be readable by the caller, in the same document set and at the revision that was read. A count
alone is not checked again. If one was removed, replaced or
revoked, or if there is no time left to check, the answer is replaced by a fixed text and the status is `partial`. A
document that was added in the meantime does not matter.

---

## Limits

| Limit | Value |
| --- | ---: |
| Documents per library | 10,000 |
| Layouts per result | 50 |
| Kinds per document set | 20 |
| Documents per page | 20, or less when `max_tool_result_chars` is reached |
| Characters of a name, title or summary | 300 |
| Characters of a kind | 80 |
| Rows per page | 100, or less when `max_tool_result_chars` is reached |
| Chosen rows per calculation | 500 |
| Tied rows | 10 |
| Units per calculation | 20 |

The agent's own limits for calls, time and characters apply as well. See the
[Retrieval Configuration Reference](../reference/RETRIEVAL_CONFIG.md).

---

## Related documentation

- [Graph Retrieval Tools Guide](RETRIEVAL_GRAPH_TOOLS_GUIDE.md)
- [Retrieval Configuration Reference](../reference/RETRIEVAL_CONFIG.md)
- [Document Libraries](USER_GUIDE_DOCUMENT_LIBRARIES.md)
