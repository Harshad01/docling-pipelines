# Design

## Context

`kg_extract` writes `kg_document_card` (kind, title, summary, party ids, date fact ids) from accepted facts. The `document_set` operator stores the column with the document's row. No code reads it. The set-level `summary` of the data card is a text that a person writes; it is empty in most sets.

The table tools already solved the hard part: which documents of a library a caller may read now (`LibraryPopulation`), a read that judges access before and with the content (`iter_tables`), and a check before delivery (`LibraryTables`).

## Goals / Non-Goals

**Goals:** the agent knows what a library holds; it can find a document before it searches; every result shows only what the caller may read at the time of the call; no new flow run.

**Non-Goals:** as in the proposal.

## Decisions

### 1. Build the overview per caller, do not store a summary

A stored summary of a set would describe documents that some readers of the set may not open. It would also be wrong after every added, replaced or removed document, and it would compete with the text that a person may write in the same field. Reading the cards of the visible documents on each call avoids all three.

Alternatives considered:
- *Write a model-made summary into the data card at the end of a flow.* Leaks through the set, and goes stale.
- *Store one summary per access group.* Access lists are per document, so there can be as many groups as documents.

### 2. Report counted kinds, not a generated sentence

Code counts the kinds. The model reads "15 invoices, 4 leases" as well as a sentence, there is no extra model call, and a count cannot be made up.

### 3. One tool for finding documents

`list_documents` covers "which documents do you have", "find the lease for the clinic" and "the invoices of Palmer". Matching is plain word containment in code over name, kind, title and summary. The result says that only card text was matched, so the agent goes on to search passages when nothing matches.

### 4. Cards guide, evidence proves

A summary is written by a model from checked facts, but the sentence itself is not checked. The agent may use it to choose documents. The citation guard accepts a document only when a passage, table row or graph fact of it was delivered.

A live run showed that the model at times writes a citation as `【doc:…】`, which the guard did not look at. It now checks both forms.

The guard works on citations. It cannot see that a sentence without a citation came from a card, or that a cited passage does not hold the claim. The prompt covers this, and the spec does not promise more.

### 5. Layers

- **Domain port:** `core/retrieval/domain/ports/` gets a card read next to the table read: requested IDs and an access predicate in, one entry per ID out. It returns name, kind, title and summary only.
- **Adapter:** the DuckDB document set reader implements it with the existing two-step read: judge access rows, select the card column for the accepted rows, judge again. All cards of a set are read with one query per step, because every query scans the table. A table without the column reads as null, which existing reads already do for other columns.
- **Application:** one service groups kinds, filters, orders and pages. It uses the population reader and the delivery record of the table tools, so there is one access rule and one check before delivery.
- **Agent:** `describe_library` and the new tool call the service. The prompt gains two sentences: look at the overview first, and never treat a card as proof.

### 6. What is checked again when the run ends

Only the documents that a page showed. Nearly every question starts with `describe_library`. If its counts and kinds were checked too, one replaced document in a large library would withhold answers that never used it. A kind, a count or a total can still say something about a document, for example a rare kind with a count of one. The caller was allowed to see it at the time of the call, and that is what the spec promises.

The check compares set, document ID and source revision. A card that was rewritten for the same source revision is not noticed.

The check ends with the run. A finished result can be fetched for up to 15 minutes without a new check, for every kind of evidence. That gap is known and has its own fix.

### 7. Time and size

- The card read of `describe_library` gets a part of the call's time, so the counts can still be returned when it runs out. This holds while the tool can still answer. A call that is stopped from outside loses its whole result, counts included.
- The tool sizes a page by its serialized length first and by 20 documents second, so the agent loop normally has nothing to cut. The next offset is part of the last item. If the loop still cuts the page, the offset is cut too and the result is incomplete, so no document is skipped unnoticed.
- With 10,000 documents in a database file, the cards were read in 0.2 seconds, and in 0.7 seconds with four runs at the same time. Batches of 100 took 2.5 seconds and did not finish in time with two runs. The limit of a call is 5 seconds.
- The agent loop cuts a long result from its end. The overview therefore lists the graphs first, then the document sets, and the kinds last, as one item per set. The kinds of all sets share half of the result limit, so a library with many sets lists fewer than 20 kinds per set.

## Risks / Trade-offs

- **A wrong card misleads the choice of document.** The card is built from accepted facts, and the extraction change makes those stricter. The agent must still read the document, so a document that was seen only as a card cannot be cited. Once other evidence of the same document was delivered, its citation stays, also when that evidence does not support the claim.
- **Cards are free text, so kinds can be spread ("invoice", "sales invoice").** Case and white space are merged. Merging synonyms is left out until a real library needs it; a classified document type already gives one spelling.
- **`describe_library` gets slower on large libraries.** One small column is read per document, bounded by the population limit and the call deadline. When the time for cards runs out before the call is stopped, counts stay and kinds are null.
- **Response time can depend on documents the caller may not read,** because their access rows are read first. The spec covers the content of results and not their timing.
- **Finding a document does not limit the passage search to it.** `vector_search` cannot filter by document yet. The agent must say so when it finds no passage of the chosen document.

## Migration Plan

None. Sets that were written with cards show them at once. Rollback removes the tool and the added fields; no data changes.

## Open Questions

None.
