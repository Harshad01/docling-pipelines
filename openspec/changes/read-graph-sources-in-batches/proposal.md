# Proposal

## Why

Every graph read proves each chunk it uses against the current attachment of a document set. The proof reads one chunk at a time and needs several storage queries for each chunk. One entity that many documents mention needs one proof for each mention.

In a library of 190 documents with 10,768 accepted facts, one proof took about 50 ms. A fact search needed up to 390 proofs and had time for about 40. In 22 test questions, 71 of 114 fact searches ended at their deadline, and most answers were marked partial. The graph queries themselves took about 0.2 seconds.

Two fixed limits stopped more reads in the same library:

- A read may fetch 1,000 graph records. Finding one entity by its ID reads every entity of the library, here about 3,200. So `expand_entity` failed in 17 of 17 calls.
- The check before an answer is delivered had 5 seconds and one read for up to 50 facts. In a test with three checks at the same time, 81 of 86 unchanged facts counted as lost. The answer is then replaced by a list of facts.

## What Changes

- A graph read proves the chunks of many mentions together, with a few storage queries for all of them.
- The access rules stay the same. The row of each document is checked before its chunks are read, and the row that carries the chunks is checked again.
- One unreadable document does not affect the proofs of the other documents.
- Both graph stores use the same step.
- Evidence is prepared for an answer with the same batch proof.
- One read may fetch 50,000 graph records instead of 1,000.
- In the check before delivery, each read has its own limits, within the time the run has left. A read that stops at a limit continues with the facts it did not reach.

## Capabilities

### New Capabilities

- `backend/graph-source-checks`: How a graph read proves many source chunks together without weaker access rules.

### Modified Capabilities

- None in the merged spec tree. The capability adds to the proof rules of the pending `backend/graph-retrieval-tools`.

## Non-goals

- Longer deadlines. One read still ends after 5 seconds, and a run after its configured time.
- Keeping proofs after a call. Every call proves its chunks again, so a removed permission applies to the next call.
- New settings, routes, columns or dependencies.

## Impact

**Layer: backend-only.** Affected code: the source chunk port with its DuckDB reader, the chunk binding, the DuckDB and Neo4j graph readers, the evidence assembly, the check before delivery and the agent hooks that call it. Stored data does not change, so no flow has to run again.

Depends on `add-graph-retrieval-tools` and `add-graph-fact-search`.
