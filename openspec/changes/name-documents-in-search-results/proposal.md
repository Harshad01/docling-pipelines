## Why

A passage of `vector_search` carries the ID of its document, but not its name. In a library of earnings presentations the agent asked for the revenue of one company, got a table of another company that did not repeat the company's name, and reported that number for the wrong company.

## What Changes

- A passage names its document in `document_name`, when the vector store has a column for it.
- The instructions tell the agent to check whose passage it is before it uses a value: in the passage, in the document name or in another passage of the same document.

## Capabilities

### New Capabilities

- `backend/library-passage-search`: what a passage of `vector_search` says about its document.

## Impact

- Code: the column mapping of a vector store, the search target, the Milvus and OpenSearch searches, the `vector_search` tool, the agent instructions.
- The REST API does not change. No flow has to run again: the flows already map the document name to a column of the vector store.
