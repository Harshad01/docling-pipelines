# Graph Retrieval Tools Guide

This guide explains how graph retrieval tools work in Docling Pipelines, covering scope resolution, access control,
traversal limits, citation recovery, and backend behavior.

## Table of Contents

- [Overview](#overview)
- [Scope and access control](#scope-and-access-control)
  - [Caller scope resolution](#caller-scope-resolution)
  - [Per-set access control](#per-set-access-control)
  - [Source attachments as access authority](#source-attachments-as-access-authority)
  - [Protected graph read exception](#protected-graph-read-exception)
  - [Isolation from document-table tools](#isolation-from-document-table-tools)
  - [Lifecycle revalidation](#lifecycle-revalidation)
- [Traversal depth, limits, and completeness](#traversal-depth-limits-and-completeness)
  - [Two-fact depth bound](#two-fact-depth-bound)
  - [Entity ambiguity](#entity-ambiguity)
  - [Endpoint validation](#endpoint-validation)
  - [Record budget](#record-budget)
  - [Evaluation scope bounds and item caps](#evaluation-scope-bounds-and-item-caps)
  - [Complete versus incomplete outcomes](#complete-versus-incomplete-outcomes)
  - [Known backend limits](#known-backend-limits)
- [Citation identities and source recovery](#citation-identities-and-source-recovery)
  - [Citation identity fields](#citation-identity-fields)
  - [Chunk binding proof](#chunk-binding-proof)
  - [Source unavailable outcomes](#source-unavailable-outcomes)
  - [Vector hydration prerequisites and constraints](#vector-hydration-prerequisites-and-constraints)
  - [Citation payload example](#citation-payload-example)
- [Tool contracts](#tool-contracts)
- [Related documentation](#related-documentation)

---

## Overview

Graph retrieval tools allow the retrieval agent to discover entities and follow source-grounded relationships across
documents in an authorized document library. The system enforces strict access control, bounded resource consumption,
and verifiable citations back to original document chunks.

---

## Scope and access control

### Caller scope resolution

When a query runs against a document library, the system resolves the caller's read scope (`ReadScope`) from current
library membership:

1. `DerivativeResolverPort.list_for_library(*, library_id=...)` returns the document sets contributing retrievable
   graph derivatives (`graph_stores`).
2. `LibraryMembershipPort` enumerates current document IDs and revision identities (`id` and `content:<doc_id_hash>`)
   for each contributing member set.
3. The reader constructs a trusted allowlist of source documents and revisions for the caller.

A caller receives access only to graph nodes and edges grounded in documents currently attached to the library and
permitted by their permissions.

### Per-set access control

Access is evaluated per contributing document set, never by merging permissions across an entire graph namespace:

| Set ACL state | Caller access rule |
| --- | --- |
| `unprotected` | Sources are visible to all authenticated callers without user filtering. |
| `protected` | Sources require the caller's principal to be in the document's current `allowed_users` list. |
| `unknown` | Sources contribute nothing to results, aliases, or traversals. |

When open and protected sets share the same graph namespace:
- Open sources remain visible to all callers.
- Protected sources remain visible only to authorized callers.
- A protected set never imposes a namespace-wide filter on open sources.
- An open set never exposes protected sources.
- An empty or missing `allowed_users` list on a protected document denies all access.
- A reserved principal is denied even when it appears in `allowed_users`.

### Source attachments as access authority

Document set storage attachments store raw `doc_id_hash` values and act as the authoritative source of truth for access
control. Graph storage stores a read-only projection of extraction output. If an attachment is updated, deleted, or has
its ACL modified, the change takes effect on the next membership enumeration.

### Protected graph read exception

Graph adapters enforce source ACLs inside every database query with parameterized predicates, before data leaves the
database engine. This allows authorized callers to query graphs derived from protected document sets safely.

### Isolation from document-table tools

Graph read access is isolated from tabular SQL query tools:
- Reading a protected graph does not grant access to the five upstream document-table query tools.
- Setting `retrieval.sql.enabled: false` leaves graph tools fully operational.
- Citation recovery reads raw chunks from document set storage or verified vector stores, never through document-table
  SQL helpers.

### Lifecycle revalidation

Graph evidence is checked against current storage when it is recovered. Source recovery proves each cited chunk against
the current attachment: its revision, its ACL for the caller, and its exact chunk text. A chunk that no longer passes is
omitted with the reason `source_unavailable`. See [Chunk binding proof](#chunk-binding-proof).

---

## Traversal depth, limits, and completeness

### Two-fact depth bound

Path discovery (`find_path`) traverses strictly along visible `Entity -> role -> Fact -> role -> Entity` connections
with at most two distinct accepted facts (one or two hops):
- A one-hop path connects two entities through a single shared fact.
- A two-hop path connects two entities through an intermediate entity sharing two distinct facts.
- Role directions are preserved without inferring causality.
- Paths are never selected globally and filtered after the fact; search explores only visible nodes.

### Entity ambiguity

`find_entities` searches visible entity names and aliases using literal substring matching after Unicode normalization:
- Homonyms (e.g., a person and a city sharing the same name) return as separate candidate entities.
- Document-local aliases (e.g., two contracts defining `Lessor` as different corporations) return as distinct entities
  with their respective source document references.
- The system never merges ambiguous entities or guesses equivalence without explicit qualifying identity support.

### Endpoint validation

`find_path` requires distinct endpoints. If `start_entity_id == end_entity_id`, the tool rejects the call immediately
with an `invalid_arguments` error rather than asserting a zero-fact self-path.

### Record budget

Every graph tool call operates under a strict budget of **1,000 record units**:

- **1 unit charged** for each record row fetched from graph storage after scope predicates are applied (document rows,
  chunk rows, local entities, mentions, aliases, facts, roles, groundings, identity support rows).
- Rows hidden by scope predicates are never fetched and never charged.
- A fetched row that subsequently fails the chunk binding proof is charged.
- Membership inventory, source hydration from document set storage, and JSON serialization do not consume record
  budget units.

A call that uses exactly 1,000 units completes normally. Reading stops when it needs the 1,001st row. The tool then
returns the complete items assembled up to that point, sets `incomplete: true`, and includes the reason code
`candidate_limit`. A budget stop never produces a complete-empty result.

### Evaluation scope bounds and item caps

For the interim evaluation scope, the following limits apply. Item caps are maxima. When a call omits `limit`, the
defaults are 20 for `find_entities`, 20 for `expand_entity`, and 5 for `find_path`.

| Parameter | Limit | Behavior on overflow |
| --- | ---: | --- |
| Library member sets | 20 | All graph targets of the library withheld as `unavailable`, response status `partial` |
| Library total documents | 2,000 | All graph targets of the library withheld as `unavailable`, response status `partial` |
| Whole-call deadline | 5.0 s | Stops execution, sets `incomplete: true`, reason `deadline` |
| `find_entities` items | 50 | Returns first 50 entities, reason `result_limit` |
| `expand_entity` items | 50 | Returns first 50 facts, reason `result_limit` |
| `find_path` items | 20 | Returns first 20 paths, reason `result_limit` |
| `get_facts` items | 50 | Returns first 50 facts, reason `result_limit`; reachable with a `document_id` selector |
| `get_chunk_context` items | 50 | Returns first 50 chunk items, reason `result_limit` |
| `get_chunk_context` distinct facts | 50 | Caps across all chunk items, reason `result_limit` |
| `get_chunk_context` distinct entity IDs | 50 | Caps across all chunk items, reason `result_limit` |
| Expansion neighboring facts | 100 | Stops expansion, reason `fanout_limit` |
| Requested fact IDs per call | 50 | Rejects call with `invalid_arguments` |
| Requested chunk refs per call | 10 | Rejects call with `invalid_arguments` |
| `neighbors` parameter range | 0 to 2 | Rejects call with `invalid_arguments` |

### Complete versus incomplete outcomes

A graph tool response always returns an envelope containing items, an `incomplete` boolean flag, and reason codes:

```json
{
  "items": [],
  "incomplete": false,
  "reasons": []
}
```

- **Complete empty** (`items: []`, `incomplete: false`, `reasons: []`): The visible graph was fully searched within
  budget and no matching entities, facts, or two-hop paths exist.
- **Incomplete** (`incomplete: true`, `reasons: [...]`): The search was truncated by a budget, deadline, or resource
  constraint. An empty items list with `incomplete: true` indicates truncation before items could be resolved, not
  proof of absence.

Standard reason codes include:
- `result_limit`: Result set reached maximum item count.
- `fanout_limit`: Graph expansion exceeded visible neighbor cap.
- `candidate_limit`: 1,000-unit record budget exhausted.
- `output_limit`: Output character budget exceeded during serialization.
- `deadline`: Per-call or remaining run deadline expired.
- `unavailable`: Graph store unreachable, unmapped, or empty.
- `source_unavailable`: Source chunk or revision verification failed.

### Known backend limits

1. **DuckDB in-process concurrency**: A read-only DuckDB file reader cannot open a database file that has an active
   in-process writer lock. When this occurs, the tool reports `unavailable`.
2. **Neo4j locate scan**: `expand_entity` and `find_path` on Neo4j fetch the scoped local entities (`LOCALS`) to derive
   projected IDs and verify them against scope. When a namespace contains approximately 1,000 local entities, this scan
   consumes the 1,000-unit record budget and returns `candidate_limit`. The file backend does not fetch these rows. It
   filters in SQL on a SHA-256 hash of each visible local entity and returns only the names whose hash equals the
   requested ID, so only matching rows are charged.
3. **Alias scan in `find_entities` (Neo4j only)**: On Neo4j, `find_entities` fetches every visible alias in scope and
   filters them in the reader. In libraries with approximately 1,000 visible aliases, the scan consumes the budget and
   returns `candidate_limit`. The file backend matches aliases in SQL with `contains(...)`, so only matching rows are
   charged.

---

## Citation identities and source recovery

### Citation identity fields

Every fact returned by graph tools carries verifiable source evidence. Citations contain:

| Field | Type | Description |
| --- | --- | --- |
| `document_id` | string | Unique identifier of the source document. |
| `chunk_sequence_number` | integer | Zero-based sequence number of the chunk within the document. |
| `quote` | string | Exact quote extracted from the source chunk. |
| `quote_start` | integer \| null | Zero-based character start offset of the quote in chunk text. |
| `quote_end` | integer \| null | Zero-based, exclusive character end offset of the quote in chunk text. |
| `source_refs` | list of strings | Source element or cell identifiers. |
| `pages` | list of integers \| null | Source page numbers from document structure (`structure.pages`), or `null` when absent. |
| `source_text` | string | Full recovered chunk text supporting the citation. |
| `document_name` | string \| null | Human-readable document name when available. |
| `document_location` | string \| null | Document path or URI when available. |

Page numbers are never inferred from chunk sequence numbers or text offsets. If page metadata is not present in
document structure, `pages` is `null`.

Quotes are checked after the chunk binding proof. Runs of whitespace are collapsed before comparison, so line breaks and
repeated spaces in the quote do not cause a mismatch. Case and all other characters must match exactly. When offsets are
present, `source_text[quote_start:quote_end]` must equal the quote under the same whitespace rule.

### Chunk binding proof

To guarantee that extracted graph facts match the exact document version currently in storage, the system executes a
chunk binding proof for every cited chunk:

1. The caller must be authorized to read the document set attachment.
2. The attachment must contain the exact document ID with matching `content:<doc_id_hash>`.
3. The chunk text stored in the graph record must be non-empty and **string-identical** to the chunk text at that
   sequence number in the authorized attachment.

If all three conditions pass, the chunk binding is proved. If any condition fails, the citation is rejected with
`source_unavailable`.

### Source unavailable outcomes

A citation fails verification with `source_unavailable` when:
- The source document was removed from the document set.
- The document content hash changed (document replaced or refreshed).
- The document was re-chunked under the same hash, altering chunk boundaries or sequence positions.
- The graph chunk text is null or empty.
- The caller lacks permission to access the granting document set.

When chunk proof fails, the failed evidence entry is dropped. The whole fact is omitted when no entry remains, when the
dropped entry is referenced by `diagnostics.value_checks`, or when dropping it would shift the index of a retained
entry. Dependent paths are dropped, and the response marks `incomplete: true` with `source_unavailable`.

### Vector hydration prerequisites and constraints

When vector stores are configured alongside document sets, vector hydration of chunk text is permitted only when:
1. The chunk binding proof is satisfied against authoritative document set storage.
2. The vector index schema documents explicit field mappings for `document_id`, `chunk_sequence_number`,
   `source_revision`, and `document_set_id`.
3. The vector store supports document-level access filtering.

Baseline vector search and protected vector hydration are supported on OpenSearch only. Protected Milvus and Weaviate
sets do not support per-document `allowed_users` filtering and remain unavailable for protected vector hydration.
Vector similarity search is never used as a fallback for unmapped or unverified chunks.

### Citation payload example

The following JSON snippet illustrates a valid graph evidence payload in `additional_info.graph_evidence`. The quote
is a substring of `source_text`, and `quote_start` and `quote_end` slice exactly that quote.

```json
{
  "graph_id": "graph-target-main",
  "fact_id": "fact-7a1b8c2d",
  "document_id": "doc-finance-report-2024",
  "statement": "Acme Corporation acquired Northwind Logistics on October 12, 2024.",
  "predicate": "acquired",
  "roles": [
    {
      "role": "acquirer",
      "entity_id": "entity-acme-corp"
    },
    {
      "role": "target",
      "entity_id": "entity-northwind-logistics"
    }
  ],
  "attributes_json": "{\"literals\":{\"effective_date\":\"2024-10-12\"},\"time\":\"October 12, 2024\",\"diagnostics\":{\"rejected_roles\":[],\"value_checks\":[],\"conflicting_proposals\":[]}}",
  "anchor_kind": "entity",
  "anchor_id": "entity-acme-corp",
  "sources": [
    "open_llm"
  ],
  "evidence": [
    {
      "document_id": "doc-finance-report-2024",
      "chunk_sequence_number": 3,
      "quote": "Acme Corporation acquired Northwind Logistics on October 12, 2024",
      "quote_start": 23,
      "quote_end": 88,
      "source_refs": [
        "section-2-paragraph-1"
      ],
      "pages": [
        4
      ],
      "source_text": "In the fourth quarter, Acme Corporation acquired Northwind Logistics on October 12, 2024, expanding its supply chain capabilities.",
      "document_name": "annual_financial_report_2024.pdf",
      "document_location": "s3://corp-docs/2024/annual_financial_report_2024.pdf"
    }
  ]
}
```

---

## Tool contracts

Documented with the tool implementation.

---

## Related documentation

- [Retrieval Configuration Reference](../reference/RETRIEVAL_CONFIG.md)
- [Operator Reference](../reference/OPERATORS.md)
- [Document Libraries Guide](USER_GUIDE_DOCUMENT_LIBRARIES.md)
- [Security Best Practices](SECURITY_BEST_PRACTICES.md)
