# Proposal

## Why

Every graph read proves each chunk it uses against the current attachment of a document set. The proof reads one chunk at a time and needs several storage queries for each chunk. One entity that many documents mention needs one proof for each mention.

In a library of 190 documents with 10,768 accepted facts, one proof took about 50 ms. A fact search needed up to 390 proofs and had time for about 40. In 22 test questions, 71 of 114 fact searches ended at their deadline, and most answers were marked partial. The graph queries themselves took about 0.2 seconds.

## What Changes

- A graph read proves the chunks of many mentions together, with a few storage queries for all of them.
- The access rules stay the same. The row of each document is checked before its chunks are read, and the row that carries the chunks is checked again.
- One unreadable document does not affect the proofs of the other documents.
- Both graph stores use the same step.

## Capabilities

### New Capabilities

- `backend/graph-source-checks`: How a graph read proves many source chunks together without weaker access rules.

### Modified Capabilities

- None in the merged spec tree. The capability adds to the proof rules of the pending `backend/graph-retrieval-tools`.

## Non-goals

- Higher limits. The record budget of one read stays at 1,000, and the deadlines stay the same. A read that needs more records still ends with `candidate_limit`.
- Keeping proofs after a call. Every call proves its chunks again, so a removed permission applies to the next call.
- New settings, routes, columns or dependencies.

## Impact

**Layer: backend-only.** Affected code: the source chunk port with its DuckDB reader, the chunk binding, and the DuckDB and Neo4j graph readers. Stored data does not change, so no flow has to run again.

Depends on `add-graph-retrieval-tools` and `add-graph-fact-search`.
