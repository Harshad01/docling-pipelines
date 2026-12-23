# Proposal

## Why

Most facts in a graph name no entity: "The tax ID is 998-99-5253." In one library of 20 invoices, 302 of 308 accepted facts were of this kind. The graph tools start from an entity name, a document ID or a fact ID, so the agent cannot find such a fact by what it says. It also has to choose between passages and graph on every step, and in tests it used the graph in one search out of ten.

## What Changes

- `vector_search` also returns facts from the graph when the library has a usable one. The agent makes one search and gets the best passages first and a few matching facts after them.
- Facts are found by words: names, numbers and identifiers in the fact and in its quote. This works on graphs that already exist, with no new index and no new flow run.
- `vector_search` accepts an optional `document_id`, so the agent can look inside one document that it already found.
- When the graph cannot be read, the passages are still returned and the result says that facts are missing.
- Facts from this search follow the same rules as facts from the graph tools: access check, source proof, and a second check before the answer is delivered.

## Capabilities

### New Capabilities

- `backend/library-fact-search`: Word search over the accepted facts of a graph, delivered together with passages in one library search that can be limited to one document.

### Modified Capabilities

- None in the merged spec tree. The capability extends `vector_search` of the pending agent host and reuses the access, evidence and delivery rules of the pending `backend/graph-retrieval-tools`.

## Non-goals

- A search over facts by meaning. Measured next to the passages, it found no more answers than the word search. It would also need a new index and a new flow run.
- A separate fact search tool, or removing one of the five graph tools.
- Search over section headings, and automatic links from an ID in one document to another document.
- Better facts. That is `improve-kg-extraction-quality`.
- New REST routes, `/ui` routing, BFF routes, Redux state or frontend work.

## Impact

**Layer: backend-only.** Affected code: the graph read port with its DuckDB and Neo4j readers, the graph part of the agent, the passage search port with its OpenSearch and Milvus adapters, and the agent prompt. The result route allows one more operation name, `search_facts`, in `graph_coverage`; its fields stay the same. No operator, Arrow schema, storage format, configuration key or dependency changes.

Depends on `add-graph-retrieval-tools`. Libraries without a graph behave as before, apart from the new `document_id` argument.
