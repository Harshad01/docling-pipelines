# Proposal

## Why

The retrieval agent can search passages and tables but cannot follow source-backed relationships between entities. Five bounded graph tools let it answer connected questions while preserving document citations and the caller's visible library scope.

## What Changes

- Add `find_entities`, `expand_entity`, `find_path`, `get_facts` and `get_chunk_context` to native tool mode only when the resolved library has an accessible graph derivative.
- Generate schemas from plain typed Python functions and Pydantic validation. Keep the existing bounded tool loop and LLM bridge; add no agent framework.
- Require current library document membership, exact graph namespace and source-document ACL checks for lookup, expansion, every path hop and citation recovery. Exclude flagged and ungrounded evidence.
- Traverse entity-to-fact-to-entity roles, with at most two facts per path. Return ambiguous entity candidates without guessing identity.
- Let the agent enter the graph at chunks from its vector hits: `get_chunk_context` takes up to 10 `(document_id, chunk_sequence_number)` refs, reads their accepted facts and mentioned entities, and can walk up to two neighbouring chunks through the stored chunk order of the same document and revision.
- Bound results, fan-out, time and evidence size. Report incomplete searches honestly; cap exhaustion cannot establish that no path exists.
- Prove each cited chunk by exactly equal text against the caller-authorised attachment chunk of the same document revision; a missing or empty graph text, a missing attachment chunk or a mismatch is unavailable. Never substitute a similar passage or fabricate page numbers.
- Extend the agent's evidence/citation handling and compare the same agent with and without graph tools on the same repaired graph.

## Capabilities

### New Capabilities

- `backend/graph-retrieval-tools`: Five typed, library-scoped graph tools, bounded visible-graph traversal, source recovery and agent evidence integration.

### Modified Capabilities

- None in the merged spec tree. The new capability explicitly adds to the proposed retrieval stack: it extends the native tool mode allowlist and permits protected graph reads only through source-filtered graph adapters. Full native agent (seven tools, plan mode), SQL-hardening, and observability capabilities represent future integration, and the proposed retrieval stack lists the agent as a non-goal; for interim evaluation, a temporary host provides the minimal agent loop, catalog adapter, and submit/poll routes with baseline tools (`describe_library` and `vector_search`, with SQL tools disabled). Existing SQL/vector restrictions remain in force.

## Non-goals

- Graph-specific REST endpoints (the only routes are the two interim evaluation submit/poll routes of the Impact section), graph browsing, raw Cypher/SQL tools, graph writes or ingestion/operator changes.
- Replacing the retrieval agent, changing plan-mode routing, adding sessions, caching agent answers or adding an agent framework.
- Cross-namespace identity joins, paths longer than two facts, chunk walks across documents or revisions, unbounded traversal, inferred relations or global paths filtered after selection.
- Rebuilding data cards/resolver rules, indexing strategies, graph migration, general aggregate queries or a new evaluation framework.
- Frontend, `/ui` routing, BFF routes and Redux changes.

## Impact

**Layer: backend-only.** Extend tool dispatch and evidence handling, the catalog adapter and graph read adapters for Neo4j/file behind domain ports. An interim evaluation scope adds two routes that the proposed retrieval stack does not define (it lists the agent as a non-goal): `POST /v2/retrieval/agent/search` returning `202` with a `query_id`, and `GET /v2/retrieval/agent/search/result/{query_id}` returning `202` while pending or `200` with the terminal `QueryResponse`. Their request body, response bodies, statuses and error behavior are pinned by the capability's “Interim agent submit and poll routes” requirement and reuse the proposed retrieval-api conventions where it specifies them; future upstream integration will merge them with the complete retrieval stack. The host also provides a minimal native tool-call capability as a stand-in seam in its own droppable commit (the existing chat adapter returns message text only), omits the graph fields of `additional_info` in the baseline arm, and adds the `retrieval_disabled` and `queue_full` codes to the existing error code list. No operator, Arrow table schema, registry or flow behavior changes.

Depends on the pending changes `add-document-set-data-card`, `add-document-library-derivatives`, `add-retrieval-service`, `add-retrieval-sql-hardening`, `add-retrieval-observability-eval`, `add-retrieval-agent`, and `add-graph-derivative`. The stored evidence comes from `add-docling-structure-preservation`, `add-kg-extract-operator` and `add-graph-store-operator`. In the retrieval stack, derivative resolution (`core/assets/derivatives/`) exists in the repository and defines data card and resolver contracts, while retrieval services and agent integration (`core/retrieval/`, SQL-hardening, observability) are proposed additions; this change must compose with their specified contracts before implementation begins.

Reuse `DerivativeResolverPort`, `acl_state`, `acl_protected` and the vector `column_mapping` fields of the derivative and retrieval changes. `LibraryDescriptor`, `DocumentSetDescriptor` and the principal check are small local stand-ins, because the proposed retrieval stack does not define them. `DerivativeResolverPort.list_for_library` provides unpaged document set derivative resolution (the interim evaluation scope is therefore limited to libraries of at most 20 sets and 2,000 documents; an incomplete membership inventory makes the whole target unavailable), while document-set storage attachments store raw `doc_id_hash` and act as the ACL authority, and `LibraryMembershipPort` yields `id` and `content:<doc_id_hash>` matching stored graph rows (where the graph reader constructs `content:<doc_id_hash>` from the attachment hash). Consume `DocumentSetDerivative.graph_stores` domain items with `backend`, `connection`, `namespace`, `extraction`, `resolution` and `retrievable` alongside flat REST sibling fields from `add-graph-derivative`; only retrievable items are tool targets, and the existing resolver is changed (task 1.1) to preserve an explicit card `retrievable: false` while an absent or null value on a legacy card stays `true`. Resolve each graph connection through server configuration nested under `retrieval.graph_stores.<backend>.<connection>` with credential expansion via `resolve_env_var` (`core/operators/operator_utils.py`; write references as `${VAR}`, because an unset `${VAR}` raises while an unset bare uppercase name is returned unchanged) (a flat block is read as `default`; omitted, null, or explicit `"default"` `connection` resolves to `default`; an unmapped connection label renders the target unavailable with partial coverage and never falls back to `default`). Card-level `retrievable` describes persistence; bounded runtime availability checks hide unreachable, unmapped, or empty-namespace targets and report partial coverage while standard retrieval continues. Writer node settings and server entries for the same connection name must point to the same database (the initialization check catches a wrong or empty database with no completed document authorized for the caller in the current scope in that namespace, not a different database that has the same namespace), and libraries on different databases use distinct connection names. No connection value is returned to library callers or exposed in tool outputs, traces or errors. No new mandatory dependency is proposed. Tests cover both graph backends, typed schema dispatch, scope/ACL failures, bounded traversal, citations and submit/poll integration. Documentation describes tool availability and incomplete answers; repository maintainers update `CHANGELOG.md` at release time.
