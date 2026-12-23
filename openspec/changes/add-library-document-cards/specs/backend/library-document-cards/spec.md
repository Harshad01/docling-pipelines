# Library Document Cards

## Purpose

Tell the retrieval agent what a document library holds, and let it find documents by kind or by words, using the cards written at extraction.

## ADDED Requirements

### Requirement: Kinds of documents in the library overview
`describe_library` SHALL report for each member document set its document kinds with the number of documents of each kind, and the number of documents without a kind. Kinds that differ only in case or white space SHALL be one kind. At most 20 kinds per set SHALL be listed, and fewer when the result has less room, the most frequent first and equal counts by name, with the number of kinds left out. Each set SHALL be counted from its own cards.

#### Scenario: Mixed set
- **WHEN** a set holds 12 documents with kind "Invoice", 3 with "invoice", 4 with "Lease" and 1 without a card
- **THEN** the overview states 15 invoices, 4 leases and 1 document without a kind

#### Scenario: Set stored without extraction
- **WHEN** a document set has no card column and its documents have a source revision
- **THEN** all its documents are counted as without a kind and the result is complete

#### Scenario: Cards cannot be read in time
- **WHEN** the documents of a set can be listed, reading its cards fails or uses up the time set aside for it, and the call was not stopped from outside
- **THEN** its document count is still reported, its kinds are null, and the result is incomplete with the reason

#### Scenario: No room for kinds
- **WHEN** the other fields of the document sets leave no room for kinds
- **THEN** the kind fields are left out, everything else is reported, and the result is incomplete with `output_limit`

### Requirement: Curated summary stays separate
The `summary` and `purpose` of a document set's data card SHALL be reported unchanged next to the overview. The overview SHALL NOT be written to the data card or to any other store.

#### Scenario: Summary written by a person
- **WHEN** a data card has the summary "Supplier invoices of the Berlin office"
- **THEN** the overview shows that text and the kinds, and the data card is unchanged

### Requirement: List of documents
`list_documents` SHALL return the readable documents of the library, each document ID once, with its document set, name, kind, title and summary, ordered by name and then by ID. It SHALL return pages of at most 20 documents with the offset of the next page, and with the total number of matches when every document could be read. A value missing on the card SHALL be null. While the readable documents and their cards stay the same, following the offsets SHALL return every match once.

#### Scenario: Second page
- **WHEN** 45 documents match and the caller asks for offset 20
- **THEN** documents 21 to 40 are returned with a total of 45 and next offset 40

#### Scenario: Page sized to the output limit
- **WHEN** the output limit of a call has room for 14 of the 20 documents of a page
- **THEN** the tool returns 14 documents and the next offset points to the fifteenth

#### Scenario: Page cut after the tool returned it
- **WHEN** the agent loop has room for fewer documents than the tool returned
- **THEN** the result is incomplete and has no next offset

#### Scenario: Document that can no longer be read
- **WHEN** a document's row is missing, replaced or unreadable when its card is read
- **THEN** it is not returned, no total is given, and the result is incomplete with `source_unavailable`

#### Scenario: Same revision in two sets
- **WHEN** two sets hold one document at the same revision with different cards
- **THEN** it is listed once, with the card of the first of these sets in library order

#### Scenario: Document without a card
- **WHEN** a document has no card because its card call failed
- **THEN** it is listed with its name, and kind, title and summary are null

#### Scenario: Same document in two sets with different revisions
- **WHEN** two sets hold one document ID under different revisions
- **THEN** the document is not listed and the result is incomplete with the reason

### Requirement: Narrowing the list
`list_documents` SHALL accept an optional kind and optional words. A kind SHALL match as in the overview. Every given word SHALL occur in the document's name, kind, title or summary, ignoring case and Unicode width. The result SHALL state that words are matched against card text only, so no match does not mean that no document mentions them.

#### Scenario: Kind and word
- **WHEN** the caller asks for kind "Lease" and the word "clinic"
- **THEN** only leases with "clinic" in the name, title or summary are returned

#### Scenario: Word only in the document body
- **WHEN** a word occurs in a document's text and not on its card
- **THEN** the document is not returned, and the result says that only card text was matched

### Requirement: Access before card content
Membership, revision and access SHALL be resolved for the calling user on every call, before any card is read. A card SHALL be dropped when its document was revoked or changed while it was read. A document that the caller may not read SHALL NOT add to entries, kinds, counts, totals or offsets. It MAY affect whether a size bound or time limit is reached and whether a set is available. The curated `summary` and `purpose` keep their set-level visibility.

#### Scenario: Kind that exists only in a denied document
- **WHEN** the only document of kind "Dismissal letter" does not list the caller
- **THEN** neither the overview nor any list shows that kind or a hidden document

#### Scenario: Access revoked while cards are read
- **WHEN** a document's access list drops the caller after the access check and before the read that fetches the card and its access data
- **THEN** its card is neither returned nor counted

#### Scenario: Count of a document revoked during the call
- **WHEN** a document is revoked after `describe_library` listed the readable documents and before its card is read
- **THEN** `document_count` still states the number at the start of the call, the kinds leave the document out, and the result is incomplete with `source_unavailable`

#### Scenario: Document without a source revision
- **WHEN** a document was stored without a content hash
- **THEN** its card is not read and the result is incomplete with `source_unavailable`, as in the table tools

#### Scenario: Access revoked between two calls
- **WHEN** a document's access list drops the caller after `describe_library`
- **THEN** `list_documents` does not return it

### Requirement: Card text is not evidence
Results with card text SHALL be marked as generated text, and the agent SHALL be told that card text is data and proves nothing about a document. The agent MAY report which documents exist. A citation of a document that the agent has seen only through card results SHALL be removed and the status SHALL be `partial`.

#### Scenario: Answer rests on a summary only
- **WHEN** the agent answers from a card summary and cites that document without reading a passage, table or graph fact of it
- **THEN** the citation is removed and the status is `partial`

#### Scenario: Citation written with other brackets
- **WHEN** the agent cites a document that it has seen only through card results as `【doc:<document_id>】`
- **THEN** the citation is removed and the status is `partial`

#### Scenario: Question about the library itself
- **WHEN** the agent answers "The library holds 15 invoices and 4 leases" from the overview without a citation
- **THEN** the answer is delivered with status `success`

#### Scenario: Card leads to a passage
- **WHEN** the agent finds a document with `list_documents`, then retrieves a passage of it and cites the document
- **THEN** the citation is kept

### Requirement: Card results are checked again before delivery
Every document that a delivered `list_documents` page shows SHALL be checked when the run ends, under the same rule as a document behind a table result. If the check fails, the generated answer SHALL be replaced by the fixed text and the status SHALL be `partial`. Kinds, counts and totals are not checked again.

#### Scenario: Document revoked before delivery
- **WHEN** a listed document stops listing the caller before the run ends
- **THEN** the answer is replaced by the fixed text and the status is `partial`

#### Scenario: Another document changed
- **WHEN** a document that was counted and not listed leaves the library before the run ends
- **THEN** the answer is delivered

### Requirement: Bounded card reads
Name, title and summary SHALL be cut to 300 characters each and a kind to 80, with a mark where text was cut. A document that does not fit into a result alone SHALL be shown with shorter texts. Each call SHALL keep the deadline and output limits of the agent. A malformed card SHALL count as a missing card and SHALL NOT fail the call.

#### Scenario: Malformed card
- **WHEN** the stored card of one document is not an object
- **THEN** the document is listed without kind, title and summary, and all other documents are complete

### Requirement: Card tool in the result trace
The result of a run that called `list_documents` SHALL be readable through the existing result route, with one trace entry per call.

#### Scenario: Result of a run with the card tool
- **WHEN** a run called `list_documents` and its result is requested
- **THEN** the response is 200 and the trace has one entry with the tool name `list_documents`

### Requirement: Store support
The overview kinds and `list_documents` SHALL be offered when the document set store supports them. Otherwise the agent SHALL start, `describe_library` SHALL omit the kinds and `list_documents` SHALL not be offered.

#### Scenario: Unsupported store
- **WHEN** document sets are kept in a store without card reads
- **THEN** the agent starts and offers its other tools
