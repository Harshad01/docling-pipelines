# Library Table Tools

## Purpose

Give the retrieval agent exact document counts and complete, bounded reads and calculations over the native tables of a document library.

## ADDED Requirements

### Requirement: Exact document counts
`describe_library` SHALL report `document_count` for each member document set and one library total that counts each document ID once. Only documents the caller may read SHALL be counted. A set whose documents cannot be listed SHALL have a null count, the library total SHALL then be null, and the result SHALL be incomplete.

#### Scenario: Document in two sets
- **WHEN** a library has two open sets with 3 and 2 documents and one document ID is in both
- **THEN** the set counts are 3 and 2 and the library total is 4

#### Scenario: Protected set
- **WHEN** a protected set holds 5 documents and lists the caller on 2 of them
- **THEN** its count is 2, and no output states that other documents exist

#### Scenario: Set in an unknown access state
- **WHEN** one member set has an unknown access state
- **THEN** its count and the library total are null and the result is incomplete with `unavailable`

#### Scenario: Empty library
- **WHEN** every member set can be listed and none holds a document
- **THEN** the library total is 0 and the result is complete

### Requirement: Access before content
The table tools SHALL resolve membership, revision and access for the calling user on every call, before any cell is read, counted, sorted or returned. A protected document SHALL be read only when its current access list names the caller; a missing or empty list, a reserved principal and an unknown access state SHALL deny. Results SHALL NOT reveal denied documents through counts, layouts, values or reasons, except for the size bound.

#### Scenario: Highest value is in a denied document
- **WHEN** the row with the highest value belongs to a document that does not list the caller
- **THEN** the maximum is taken from the caller's own documents and nothing refers to the denied row

#### Scenario: Access revoked between two calls
- **WHEN** a document's access list drops the caller after `list_tables` and before `read_table_rows`
- **THEN** the second call returns none of its rows

#### Scenario: Document replaced during a call
- **WHEN** a document's revision or access changes between the membership read and the read of its cells
- **THEN** its cells are discarded and the result is incomplete with `source_unavailable`

### Requirement: Table layouts
`list_tables` SHALL group headed tables into layouts by their header names, ignoring case and white space, and SHALL return for each layout a `table_id`, its column names, and its table, row and document counts. The `table_id` SHALL be the same for the same header names in every call. Column names in one layout SHALL be unique. Tables without a header row SHALL be counted and not offered.

#### Scenario: Header spelled without a space
- **WHEN** one document heads a column "Networth" and the others "Net worth", with all other headers equal
- **THEN** all of these tables are one layout

#### Scenario: Stacked and merged headers
- **WHEN** a header "2024" spans two columns above "Q1" and "Q2"
- **THEN** the columns are named "2024 / Q1" and "2024 / Q2", and a data cell that spans several rows or columns has its value in each of them

#### Scenario: Table without headers
- **WHEN** a library holds a table with no header cell
- **THEN** it is in no layout, and the result states how many such tables exist

#### Scenario: Library without tables
- **WHEN** every document can be read and none has a table
- **THEN** the result has no layout and is complete

### Requirement: Paged table rows
`read_table_rows` SHALL return the rows of one layout in document and row order, or sorted by one column, with `rows_total`. Its last item SHALL be the `next_offset` of the following page, which is null after the last row. Following `next_offset` SHALL return every row exactly once while the library is unchanged. A call MAY select columns and one document. Values SHALL be returned as written in the document, with white space collapsed to single spaces, and with the document ID and name.

#### Scenario: Complete read
- **WHEN** a layout has 85 rows and the caller follows `next_offset` until it is null
- **THEN** 85 different rows were returned

#### Scenario: Page cut by a size limit
- **WHEN** the run has too little room left for a whole page of rows
- **THEN** the result is incomplete with `output_limit` and holds no `next_offset`, so that no row is skipped

#### Scenario: Numeric sort
- **WHEN** more than half of the filled values of a column are numbers and rows are sorted in descending order by a column with the values "998,00", "32 494,00" and "1 200,50"
- **THEN** the order is "32 494,00", "1 200,50", "998,00", and rows without a number come last

#### Scenario: Rows of one document
- **WHEN** a call names a document ID the caller may read
- **THEN** only rows of that document are returned and counted

#### Scenario: Unknown layout, column or document
- **WHEN** a call names a `table_id`, column or document that the caller's library does not have
- **THEN** the call returns no rows and a fixed note, the same for hidden and missing names

### Requirement: Row identifiers
`read_table_rows` SHALL return every row with a `row_id` that depends on its document, the revision of that document and the row's position, and not on the order or selection of the call.

#### Scenario: Same row in two calls
- **WHEN** the same row is read twice, once sorted and once for its document only, while the document is unchanged
- **THEN** both results give it the same `row_id`, and no other returned row has it

### Requirement: Calculations over a column
`calculate_table_column` SHALL compute `sum`, `average`, `minimum` or `maximum` over every row of a layout, or of one document, using exact decimal arithmetic. Results SHALL be separate for each currency or unit. A minimum or maximum SHALL come with the rows that hold it, including ties, up to 10 rows and with the number of tied rows. The result SHALL state how many rows were used, had no number, and were left out as total rows.

#### Scenario: Decimal comma and grouped digits
- **WHEN** a column holds "32 494,00" and "998,00"
- **THEN** the maximum is 32494.00 and the sum is 33492.00

#### Scenario: Two currencies
- **WHEN** a column holds "$ 10.00", "$ 5.50" and "€ 7.00"
- **THEN** the sum is 15.50 for `$` and 7.00 for `€`, and no combined value is given

#### Scenario: Total row in the table
- **WHEN** the first cell of a row is "Total"
- **THEN** the row is not used and the result reports one total row

#### Scenario: Ambiguous number
- **WHEN** a column holds "1,234" and no number in that table shows which mark separates decimals
- **THEN** the value is not used, the result counts it and gives it as an example, and the result is incomplete

#### Scenario: Tie for the maximum
- **WHEN** two rows hold the highest value
- **THEN** both rows are returned

### Requirement: Calculations over chosen rows
`calculate_table_column` MAY take the `row_id` values of up to 500 rows and SHALL then use those rows only, each once, with the same rules for units, unreadable numbers and total rows. When any of them does not name exactly one row the call can read now, the result SHALL hold no value, name some of the missing identifiers and carry a fixed note. The agent's instructions SHALL state that numbers are added by this tool and not by the model.

#### Scenario: Sum of the items of a kind
- **WHEN** a column holds 10.00, 20.00 and 30.00 and the call names the rows with 10.00 and 30.00
- **THEN** the sum is 40.00 and the result reports two used rows

#### Scenario: Row named twice
- **WHEN** a call names the same `row_id` twice
- **THEN** its number is used once

#### Scenario: Document changed after its rows were read
- **WHEN** the document of a chosen row has another revision than when its `row_id` was read
- **THEN** no value is returned and the note is `row_not_found`

### Requirement: Exact values
Sums, minimums and maximums SHALL be exact. An average SHALL be rounded to two decimals more than its numbers have. A number with more than 28 digits or with two signs SHALL be handled as unreadable.

#### Scenario: Average of small numbers
- **WHEN** a column holds 0.00001 and 0.00003
- **THEN** the average is 0.0000200

#### Scenario: Very long number
- **WHEN** a value has 41 digits
- **THEN** it is not used, the result counts it as unreadable, and the result is incomplete

### Requirement: Damaged tables
A document SHALL be handled as unreadable when its table list is not a list, when a stored table has no valid size or more than 1,000,000 positions, or when its cells overlap, lie outside the table, cover nothing or have a role that is not true or false.

#### Scenario: Two cells at one position
- **WHEN** two cells of a stored table cover the same row and column
- **THEN** no value of that document is used and the result is incomplete with `source_unavailable`

### Requirement: Repeated amounts
Every calculated value SHALL carry a fixed note that other tables can repeat the same amounts or hold totals of a whole document, and that results of different tables must not be added or compared.

#### Scenario: Lines and summary hold the same amounts
- **WHEN** documents hold a line table and a summary table with the same net worth and the column is summed in one of them
- **THEN** the result covers that table only and carries the note about repeated amounts

#### Scenario: Summary holds a larger amount than any line
- **WHEN** the maximum of a column is read from the line table and a summary table with other headers holds the document total under the same column name
- **THEN** the result names the row of the line table and carries the note about repeated amounts

#### Scenario: Line and summary tables with identical headers
- **WHEN** a document has a line table and a summary table with the same headers and its total row has no known total label
- **THEN** both belong to one layout, and the row that holds the maximum is returned so the total can be recognized

### Requirement: Size bound
The bound of 10,000 documents SHALL count every stored document, so that the work stays bounded before access is known. Reaching it SHALL show only that the library is above the bound.

#### Scenario: Readable documents below the bound
- **WHEN** a library holds more than 10,000 documents and the caller may read 5 of them
- **THEN** the reason is `candidate_limit`, and no number of documents is given

### Requirement: Stated coverage
A table result SHALL be complete only when every document the caller may read was read. When the time limit is reached or the library exceeds 10,000 documents, the tools SHALL return no rows and no calculated values, with the reason. When single documents cannot be read, the tools SHALL use the others and report `source_unavailable`. An incomplete table result SHALL make the run status `partial`.

#### Scenario: Time limit during a calculation
- **WHEN** the call deadline passes before the last document is read
- **THEN** no value is returned and the reason is `deadline`

#### Scenario: Document stored without structure
- **WHEN** one document of the library has chunks without native structure
- **THEN** results cover the other documents and are incomplete with `source_unavailable`

#### Scenario: Library above the bound
- **WHEN** a library holds more than 10,000 documents
- **THEN** counts are null, table calls return no values, the reason is `candidate_limit`, and passage search still works

### Requirement: Table evidence in the answer
Documents returned by a table tool SHALL be citable, and a citation of any other document SHALL be removed. Traces and logs SHALL NOT contain table values, column names or document names.

#### Scenario: Answer cites a row's document
- **WHEN** the answer cites the document of the row with the maximum
- **THEN** the citation is kept

### Requirement: Table tools appear in the result trace
The result of a run that called a table tool SHALL be readable through the existing result route. Each call of a table tool SHALL be one entry of `additional_info.agent_trace` with the same fields as any other tool call.

#### Scenario: Result of a run with a table tool
- **WHEN** a run called `list_tables` and its result is requested
- **THEN** the response is 200 and the trace has one entry with the tool name `list_tables`

### Requirement: Table evidence is checked again before delivery
Before delivery, every document behind a table result that was ready in time SHALL still be readable by the caller, in the set it was read from and at the revision that was read. A result that came too late, a count alone and an answer without table results are not checked. If a document is not readable, or the check fails or does not finish in the remaining time, the generated answer SHALL be replaced by a fixed text without document content and the status SHALL be `partial`.

#### Scenario: Document revoked before delivery
- **WHEN** a document behind a table result stops listing the caller after the answer was generated
- **THEN** the answer is replaced by the fixed text and the status is `partial`

#### Scenario: Document added before delivery
- **WHEN** a new document, or a copy of a read document at the same revision, joins the library after the table read
- **THEN** the answer is delivered

### Requirement: Tool availability
The agent SHALL offer the table tools in runs with and without graph tools, under the call, time and size limits of the run. By default a run SHALL allow at most 16 model calls and 24 tool calls. Arguments SHALL be validated strictly before any read. The agent's instructions SHALL state that passage search is not a complete list.

#### Scenario: Unknown argument
- **WHEN** the model sends an argument the tool does not define
- **THEN** the call fails with `invalid_arguments` and nothing is read

### Requirement: Table tools need the DuckDB document set store
Without graph tools, when the document sets are not stored in DuckDB or their reader cannot be built, the agent SHALL offer no table tools and no counts, and the other tools SHALL keep working. A run with graph tools keeps their requirement of the DuckDB store.

#### Scenario: Other document set store
- **WHEN** the document sets are stored in PostgreSQL and graph tools are off
- **THEN** the agent starts and offers `describe_library` without counts and `vector_search`
