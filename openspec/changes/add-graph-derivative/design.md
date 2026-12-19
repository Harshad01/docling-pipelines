# Design

## Context

This change extends the document set data card provenance foundation (`add-document-set-data-card`) and the derivative resolution framework (`add-document-library-derivatives`). In that architecture, `DocumentSetOperator` captures execution provenance through `DataCardRunBuilder`, which inspects the compiled DAG `flow_definition` to record upstream ancestors plus downstream `vectordb` sinks (and no other downstream node). Downstream consumers resolve derivatives at query time via `DerivativeResolverPort` and inspect `vector_stores` directly on `DocumentSetDerivative` without accessing flow definitions or persistence internals.

A document library comprises multiple document sets, each created by its own pipeline flow. Flows can target different graph database instances across distinct infrastructure environments, and users can operate multiple libraries concurrently. Graph stores follow the same named-connection label model as upstream vector sinks: the writer node keeps its own provider-specific connection settings in the flow; the data card records only an optional non-secret label (`connection`, recorded as `null` when omitted) alongside backend and namespace; and downstream readers map `(backend, connection)` to a configured entry in server settings (`retrieval.graph_stores.<backend>.<connection>`), treating `null` as `default` and never falling back to `default` for an unmapped explicit label.

Sibling changes introduce `graph_store` (a Storage category operator supporting persistent Neo4j and local file storage with resolution thresholds) and `kg_extract` (an Extract category compute operator with inference provider, model, and fact extraction sources). Knowledge graph stores integrate into this framework as a sibling field `graph_stores` alongside `vector_stores` on `DocumentSetDerivative`, adhering to the same latest-run-per-flow, union, newest-wins de-duplication, conflict reporting, and per-set access control principles.

## Goals / Non-Goals

**Goals:**
- Provide typed data card domain models, operator allowlist entries, and builder rules for persistent `graph_store` and `kg_extract` execution records so graph fields survive card load and serialize round trips without exposing credentials, hosts, database names, filesystem storage paths, or `embedding_provider_config`.
- Record the resolution embedding model (`provider` and `model_id`) used by `graph_store` for entity name resolution so retrieval can check it against `retrieval.embeddings.allowed_models`.
- Validate `graph_store.connection` against `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, recording `null` when omitted and omitting the derivative store when an invalid explicit label bypasses flow validation.
- Record explicit producing-extraction associations in the data card via DAG edge traversal using `producing_extraction_node_ids: list[str]` (length 0 or 1), resolving extraction pairing unambiguously for extraction-backed and lexical-only sinks.
- Enforce flow validation restricting each pipeline flow definition to at most one `kg_extract` node during normal validation, rejecting multi-extractor topologies with an explicit error naming the node.
- Extract observed fact sources (`structure`, `open_llm`, `schema_llm`) directly from the stored table's `kg_facts` column and union them across micro-batches of the same job run in `DataCardService.record_run` as a named exception to run entry replacement.
- Establish the recommended dual-branch DAG topology joining vector and graph branches before a terminal `document_set` node via column inner join on `id`, qualifying row survival to unique IDs present in both branch outputs and separating row survival from sink write success.
- Resolve `graph_stores` as a sibling of `vector_stores` on `DocumentSetDerivative` with deterministic latest-run precedence, de-duplication keyed by `(backend, connection, namespace)` with `null` as its own distinct value, paired extraction details, and static card-level retrievability.
- Withhold ambiguous graph targets in `list_for_library` when a document set shared by two or more libraries resolves to two or more distinct graph targets with no library-to-target binding in the card.
- Enforce per-contributing-document-set access control aligned with `add-graph-retrieval-tools`, outputting only per-set identifiers and ACL states while keeping document ID enumeration outside this change.
- Add one owned set-level derivatives route (`GET /api/v1/document-sets/{document_set_id}/derivatives`) returning a flat redacted DTO (`viewer` role) with `vector_stores` and `graph_stores` siblings and strict exclusion of connection strings, hostnames, ports, database names, filesystem paths, credentials, and `embedding_provider_config`.
- Express `is_derivative_available` in library member listings as a pending modified delta of the upstream library listing requirement (vector store or retrievable graph store).

**Non-Goals:**
- Implementing graph database adapters, Cypher query execution, or local file storage formats (handled by `add-graph-store-operator`).
- Implementing LLM prompts, admission filters, or fact extraction execution (handled by `add-kg-extract-operator`).
- Supporting multiple `kg_extract` nodes feeding one graph store (or multiple extractors within one flow); combining multiple extraction models and fact sets is deferred as future work requiring dedicated resolution design.
- Implementing a library-level derivatives REST route (`GET /api/v1/document-libraries/{library_id}/derivatives`), which is deferred as future work.
- Implementing retrieval services or query execution (handled by `add-graph-retrieval-tools`).
- Enumerating current member document IDs for retrieval (owned by `add-graph-retrieval-tools`).
- Recording a `graph_store` node placed downstream of `document_set`.
- Designing frontend UI canvases or visualization panels (handled by `add-document-library-pages`).
- Supporting cross-library entity identity federation, library-to-target bindings in cards, or cross-namespace merging during retrieval.

## Decisions

### Decision 1: Typed Card Models, Allowlist, Label Validation, and Resolution Embedding

**Context:** The upstream data card loader (`from_dict`) ignores unknown keys, and `DataCardRunBuilder` records only allowlisted operator types. Sibling operator specifications define `graph_store` with its own writer-only connection settings in the flow config (for Neo4j: `uri`, `username`, `password` supporting `vault://` references, optional `database` defaulting to `"neo4j"`; for file: persistent `storage_path`, rejecting `:memory:`), optional non-secret connection label `connection`, `namespace`, `embedding_provider`, `embedding_model`, `embedding_provider_config`, and `merge_above`. `kg_extract` exposes `provider`, `model_name`, and produces facts with source attributions in `kg_facts`. `DocumentSetOperator` stores documents and invokes `DataCardRunBuilder` with configuration, stored table, and execution stats; it does not record runs for empty tables.

**Decision:**
1. Add typed dataclasses in `src/docpipe/core/assets/document_sets/domain/models/data_card.py` and parse/serialize them explicitly in `from_dict` / `to_dict` so they survive load and serialize round trips instead of being dropped as unknown keys:
   - `DataCardGraphEmbedding(provider: str | None, model_id: str | None)`
   - `DataCardGraphResolution(strategy: str, merge_above: float, embedding: DataCardGraphEmbedding | None)`
   - `DataCardExtractionDetails(provider: str | None, model_id: str | None, sources: list[str])`
   - On `DataCardDerivativeStore`: reuse `connection: str | None` (default `None`, never `"default"`), and add `resolution: DataCardGraphResolution | None = None`, `retrievable: bool | None = None`, and `producing_extraction_node_ids: list[str] = field(default_factory=list)` (length 0 or 1).
   - On `DataCardOperator`: add `extraction: DataCardExtractionDetails | None = None`.
   - Mirror these nested fields in `DataCardResponse` DTOs and mappers so `GET /api/v1/document-sets/{document_set_id}/data-card` preserves them on read.
2. Allowlist `graph_store` and `kg_extract` in `DataCardRunBuilder` and map only approved non-secret fields:
   - `graph_store.provider` -> `derivative_store.name` (`neo4j` or `file`)
   - `graph_store.connection` -> `derivative_store.connection` (`null` when omitted or `null`, never `"default"`)
   - `graph_store.namespace` -> `derivative_store.path`
   - `graph_store.merge_above` -> `derivative_store.resolution.merge_above` (finite float, default `0.88`)
   - `derivative_store.resolution.strategy` -> fixed identifier `contextual`
   - `graph_store.embedding_provider` (lower-cased; omitted / `null` if unset or a `vault://` reference) and `graph_store.embedding_model` -> `derivative_store.resolution.embedding` (`null` when neither is configured for lexical-only stores), so retrieval can check `(provider, model_id)` against `retrieval.embeddings.allowed_models`
   - `derivative_store.retrievable` -> static `True` for every valid recorded persistent graph store
   - `kg_extract.provider` -> `operator.extraction.provider` (omitted if `vault://`)
   - `kg_extract.model_name` -> `operator.extraction.model_id`
   - `operator.extraction.sources` -> unique sorted fact-producing sources (`structure`, `open_llm`, `schema_llm`) extracted from the stored table's `kg_facts` column (empty list `[]` if zero facts were produced)
3. Validate `graph_store.connection` against `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, matching the upstream `vectordb.connection` pattern:
   - Flow validation rejects any non-matching explicit value with an error naming `connection` and never echoing the value.
   - If validation is disabled and an invalid explicit `connection` reaches `DataCardRunBuilder`, the builder omits that node's `derivative_store` entry rather than recording `null` (because retrieval interprets `null` as `default`).
4. Named exception to run replacement: in `DataCardService.record_run`, upstream states that recording the same job run replaces its entry while preserving `executed_at` and summing document counts. As an explicit named exception for `kg_extract` operator entries within the same flow, job, and job run ID (matched by `node_id`), the replaced run keeps the idempotent union of `extraction.sources` from the prior entry and the incoming micro-batch. A different job run does not inherit an older run's sources.
5. Strictly omit all connection parameters (`uri`, `url`, `host`, `port`, `username`, `password`, `database`, `storage_path`, `api_key`) and the entire `embedding_provider_config` object from data cards and derivative REST DTOs.

**Alternatives Considered:**
- *Recording `"default"` instead of `null` for omitted connections:* Rejected because upstream vector sinks record `null` for default connections; mixing `null` and `"default"` creates two label models on one card and splits de-duplication keys.
- *Omitting resolution embedding metadata from the card:* Rejected because retrieval must validate the graph store's name-resolution `(provider, model_id)` against `retrieval.embeddings.allowed_models` (fail closed).
- *Replacing `extraction.sources` outright on micro-batch re-recording:* Rejected because earlier micro-batches of the same run would lose their observed source attribution.

### Decision 2: Modeled Producing-Extraction Association via DAG Ancestry and Single-Extractor Rule

**Context:** Pipelines may configure knowledge graph extraction or operate in lexical-only mode. Combining multiple extraction models or multiple extractors feeding one graph store is deferred as future work.

**Decision:**
1. On `DataCardDerivativeStore`, `producing_extraction_node_ids: list[str]` holds at most one identifier.
2. During card construction, `DataCardRunBuilder` traces backward along input edges in `flow_definition` from each `graph_store` node to its upstream `kg_extract` ancestor.
3. If no upstream extractor exists (lexical-only store), `producing_extraction_node_ids` is `[]` and resolved `extraction` is `null`.
4. If an upstream extractor exists, `producing_extraction_node_ids` holds that single node ID, and resolved `extraction` carries its provider, model identifier, and observed sources.
5. During normal validation, `FlowValidator` rejects any flow definition with more than one `kg_extract` node (sequential, parallel, or on separate branches) with an error naming the offending node. Zero or one extractor is accepted, including one extractor feeding multiple graph sinks. `global_config.disable_validation` skips validation as configured.
6. Across different flows writing to the same `(backend, connection, namespace)`, cross-flow newest-wins precedence applies, and discrepancies in `merge_above` or `extraction.model_id` record `DerivativeConflict(provider=backend, kind="resolution_threshold" | "extraction_model")`.

**Alternatives Considered:**
- *List-proximity pairing:* Rejected because definition order in branched DAGs creates non-deterministic pairings.
- *Ad-hoc multi-extractor precedence:* Rejected because combining multiple extractors without a formal fact-merging contract risks corrupting graph data.

### Decision 3: Dual-Branch Terminal Document Set Topology, Downstream Rule, and Failure Separation

**Context:** Pipelines indexing both vectors and knowledge graphs branch after chunking. Upstream `DataCardRunBuilder` inspects upstream ancestors of `document_set` plus downstream `vectordb` sinks, and no other downstream node. A `graph_store` placed after `document_set` is therefore not recorded.

**Decision:**
1. Place `document_set` as the terminal node after both branches, joining the vector branch (`embeddings` -> `vectordb`) and the graph branch (`kg_extract` -> `graph_store`) before `document_set` with `MergeOperator` (`merge_type: "columns"`, `column_option: "inner_join"` on `id`).
2. Keep the terminal join contract as-is and do NOT add downstream `graph_store` discovery. A `graph_store` placed after `document_set` is not recorded in the data card.
3. Scope the join guarantee accurately: `document_set` receives one row per **unique document ID present in both branch outputs**. A row missing from one branch output (for example because an upstream embedding or extraction step failed or dropped that document) does not survive the inner join.
4. Separate row survival and card recording from sink publication success:
   - Both `vectordb` and `graph_store` return pass-through rows with separate failure metadata for failed writes.
   - A joined row reaching `document_set` and the recorded card ancestor **can coexist with a failed graph write or a failed vector write** recorded in execution metadata.
   - Retrying the failed run with micro-batching on or off updates the failed sink and preserves idempotent run recording (keeping `executed_at`, summing document counts across batches of the same run, and unioning `extraction.sources`).
5. Preserve existing `MergeOperator` behavior without custom row-merge validator rules: overlapping row merge (`merge_type: "rows"`) fails on duplicate ID collision, while disjoint row merge succeeds.

**Alternatives Considered:**
- *Recording downstream `graph_store` nodes:* Rejected to stay aligned with the upstream downstream-sink rule (`vectordb` only) and avoid recording graph sinks that run after `document_set` has already persisted its card.
- *Adding a custom row-merge validator rule:* Rejected because it would break legitimate disjoint branching flows that concatenate distinct document sets.

### Decision 4: Shared-Set Library Ambiguity and Per-Contributing-Set Access Control

**Context:** Multiple document sets within a library can share a graph namespace with different ACL flags, and one document set can belong to multiple libraries. Data cards are set-scoped and carry no `library_id` binding. In addition, upstream `add-retrieval-service` treats `unknown` as `protected` for vectors and still searches filterable vector stores.

**Decision:**
1. Access control is evaluated per contributing document set, never per namespace, aligned with `add-graph-retrieval-tools`:
   - `propagate_source_acls: false` -> `acl_state = "unprotected"`, `acl_protected = False` (removes only that set's `allowed_users` check).
   - `propagate_source_acls: true` -> `acl_state = "protected"`, `acl_protected = True` (requires that set's current source `allowed_users` check).
   - Unrecorded or `null` `propagate_source_acls` -> `acl_state = "unknown"`, `acl_protected = True` (contributes no graph evidence).
2. Explicit difference from upstream vector rule: upstream treats `unknown` as `protected` for vectors and still searches filterable stores; the graph rule is stricter on purpose (`unknown` contributes nothing).
3. Derivative resolution outputs only per-set `document_set_id`, `acl_state`, `acl_protected`, and `graph_stores`. Current document ID enumeration belongs to `add-graph-retrieval-tools`, not this change.
4. Shared set in two or more libraries:
   - `DerivativeResolverPort.get_for_document_set(*, document_set_id)` is set-scoped and returns all distinct resolved `graph_stores` targets for the set.
   - `DerivativeResolverPort.list_for_library(*, library_id)` checks whether a member set is shared across two or more libraries (via internal `DataCardSourcePort.is_shared_document_set`).
   - If a shared set resolves to **one** distinct `(backend, connection, namespace)` graph target, `list_for_library` returns that target normally (per-library document ID membership and per-set ACL isolate reads in retrieval).
   - If a shared set resolves to **two or more** distinct `(backend, connection, namespace)` graph targets, there is no card-level binding identifying which target belongs to which library. `list_for_library` MUST withhold those ambiguous targets from the library's `graph_stores` and emit `DerivativeConflict(provider=backend, kind="ambiguous_library_target")` per ambiguous target backend (omitting namespace, connection, and other library IDs) so downstream consumers report incomplete coverage instead of querying the wrong library's graph.
   - If a non-shared set (member of one library) resolves to two distinct graph targets, `list_for_library` returns both normally.
5. `DerivativeResolverPort` keeps its exact upstream signatures (`list_for_library(*, library_id)` and `get_for_document_set(*, document_set_id)`); no paging parameters or new methods are added to the public port.

**Alternatives Considered:**
- *Blanket namespace-wide protection override:* Rejected because it hides open document sets sharing a graph store with restricted sets.
- *Picking the newest or first graph target for a shared multi-target set:* Rejected because it silently routes one library's queries to another library's graph.
- *Adding document ID enumeration to derivative resolution:* Rejected because data cards do not store dynamic document membership catalogs.

### Decision 5: Sibling `graph_stores`, Owned Set-Level REST Route, and Pending Library Listing Delta

**Context:** Upstream `DocumentSetDerivative` places `vector_stores` directly on the dataclass (no `derivative_stores` wrapper) and defines no derivatives REST route. Downstream UI pages need one set-level redacted endpoint to display derivative metadata without exposing secrets or paths.

**Decision:**
1. Place `graph_stores: list[GraphStoreDerivative]` directly as a sibling of `vector_stores` on `DocumentSetDerivative`. Do not introduce a `derivative_stores` wrapper object anywhere in domain models or REST responses.
2. `GraphStoreDerivative` and `GraphStoreResponse` expose safe allowlisted fields only:
   - `backend: str` (`neo4j` or `file`)
   - `connection: str | None` (non-secret connection label; `null` when omitted)
   - `namespace: str` (graph namespace string)
   - `extraction: GraphExtractionSpec | None` / `GraphExtractionResponse | None`
   - `resolution: GraphResolutionSpec` / `GraphResolutionResponse` (including `strategy`, `merge_above`, and `embedding: {provider, model_id} | None`)
   - `retrievable: bool` (static `True`)
3. De-duplication and conflict detection key: `(backend, connection, namespace)` with `null` as its own distinct value, matching upstream vector de-duplication `(provider, connection, path)`.
4. Reader connection resolution (performed in `add-graph-retrieval-tools`):
   - Server configuration uses `retrieval.graph_stores.<backend>.<connection>` with a `default` entry (a flat backend block reads as `default`).
   - Missing or `null` `connection` maps to `default`; a mapped label uses that entry; an unmapped explicit label never falls back to `default`.
   - Readers check `resolution.embedding` (`provider`, `model_id`) against `retrieval.embeddings.allowed_models` (fail closed).
   - Writer node settings and the server entry for the same connection name must point to the same database; the specs do not verify that they match.
5. Own ONE set-level REST route: `GET /api/v1/document-sets/{document_set_id}/derivatives`:
   - Requires the `viewer` role.
   - Returns flat `DocumentSetDerivativesResponse` mirroring `DocumentSetDerivative` (`document_set_id`, `updated_at`, `vector_stores`, `graph_stores`, `acl_state`, `acl_protected`, `purpose`, `summary`, `language`, `conflicts`), with no `derivative_stores` wrapper.
   - Returns `404` for an unknown `document_set_id` and `400` for a malformed UUID.
   - Strictly excludes URIs, hostnames, ports, usernames, passwords, tokens, API keys, database names, filesystem storage paths, and `embedding_provider_config`.
   - Conflict items expose only `provider` and `kind` (`resolution_threshold`, `extraction_model`, or `ambiguous_library_target`), omitting model IDs, namespaces, connections, paths, and other library IDs.
   - A library-level derivatives REST route (`GET /api/v1/document-libraries/{library_id}/derivatives`) is NOT part of this change and is future work.
6. Library member listing (`GET /api/v1/document-libraries/{library_id}/document-sets`):
   - Keep the updated rule as an added requirement in this change until upstream `add-document-library-derivatives` archives, at which point it becomes a modified delta of `backend/document-libraries-api` "List document sets in a library".
   - Preserves upstream's full behavior (`DocumentSetsRetrieved`, `documents: null` for zero docs, `404` unknown library, `propagate_source_acls` from the card or `null`, ignoring `metadata`) and updates `is_derivative_available` to true when the resolved derivative for that library entry has at least one vector store or retrievable graph store, and false when it resolves to none.

**Alternatives Considered:**
- *Keeping a library-level derivatives REST route:* Rejected because no current consumer in this scope requires it and adding it expands the public surface unnecessarily; it remains future work.
- *Wrapping `vector_stores` and `graph_stores` under `derivative_stores`:* Rejected because upstream `DocumentSetDerivative` places `vector_stores` at the top level.

## DDD Layer Architecture

```text
src/docpipe/
├── core/
│   ├── assets/
│   │   ├── derivatives/
│   │   │   ├── domain/
│   │   │   │   ├── models/
│   │   │   │   │   └── derivative.py         # GraphStoreDerivative, GraphExtractionSpec, GraphResolutionSpec, GraphResolutionEmbeddingSpec; DocumentSetDerivative.graph_stores
│   │   │   │   └── ports/
│   │   │   │       ├── derivative_resolver.py # DerivativeResolverPort (unchanged upstream signatures)
│   │   │   │       └── data_card_source.py    # DataCardSourcePort (+ internal is_shared_document_set)
│   │   │   ├── application/
│   │   │   │   └── services/
│   │   │   │       ├── derivative_resolution.py    # DerivativeResolution pure static helpers
│   │   │   │       └── derivative_query_service.py # Implements DerivativeResolverPort + shared-set ambiguity withholding
│   │   │   └── adapters/
│   │   │       └── data_card_source_adapter.py    # Adapts DataCardService, DocumentSetService, DocumentLibraryService
│   │   └── document_sets/
│   │       ├── domain/
│   │       │   └── models/
│   │       │       └── data_card.py          # DataCardGraphEmbedding, DataCardGraphResolution, DataCardExtractionDetails
│   │       └── application/
│   │           └── services/
│   │               └── data_card_service.py  # Same-run micro-batch source union exception
│   └── operators/
│       └── document_sets/
│           ├── document_set_operator.py      # Invokes card recording after table storage
│           └── data_card_run_builder.py      # Allowlists graph_store & kg_extract; keeps downstream rule vectordb-only
├── api/
│   ├── dto/
│   │   ├── data_card_dto.py                  # Mirrors typed graph and extraction fields on DataCardResponse
│   │   ├── derivative_dto.py                 # Flat DocumentSetDerivativesResponse, GraphStoreResponse, GraphExtractionResponse, GraphResolutionResponse, GraphResolutionEmbeddingResponse
│   │   └── derivative_mapper.py              # Maps domain derivative models to flat redacted DTOs
│   └── routes/
│       ├── document_sets.py                  # GET /api/v1/document-sets/{document_set_id}/derivatives (viewer)
│       └── document_libraries.py             # is_derivative_available includes retrievable graph stores
```

## Risks / Trade-offs

- **[Risk] Mismatch between writer flow settings and reader server configuration**
  - *Mitigation:* Writer node settings and the server entry for the same connection name must point to the same database; the specs do not verify that they match. Distinct libraries targeting different databases use distinct connection names.
- **[Risk] Unmapped explicit connection label on the reader side**
  - *Mitigation:* Invalid labels fail flow validation and are omitted by the card builder if validation is bypassed; unmapped valid labels are never routed to `default`.
- **[Risk] Inner join drops a document when one branch fails**
  - *Mitigation:* The join guarantee is explicitly scoped to unique IDs present in both branch outputs, and row survival is distinguished from sink publication success. One-sided failure and retry tests cover both micro-batching modes.
- **[Risk] Shared document set with multiple graph targets across two libraries**
  - *Mitigation:* `list_for_library` withholds ambiguous targets and emits `ambiguous_library_target` without leaking cross-library identifiers, preventing silent routing to the wrong library's graph.
- **[Risk] Unknown ACL state exposing confidential graph data**
  - *Mitigation:* Stricter than upstream vector handling on purpose: `unknown` contributes no graph evidence.
- **[Risk] Upstream card loader dropping new graph fields**
  - *Mitigation:* Typed dataclasses, explicit `from_dict` / `to_dict` handling, allowlist entries, and round-trip serialization tests pin every graph and extraction field.

## Migration Plan

1. Backward compatible: existing document sets without graph sinks resolve `graph_stores` as an empty list.
2. Older stored cards continue to load cleanly with new optional graph fields defaulting to `null` or `[]`.
3. Rollback requires no database schema migrations, as data card fields live inside existing JSON metadata storage.
