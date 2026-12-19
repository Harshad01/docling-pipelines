# Spec Delta

## Purpose

The graph-derivative capability specifies data card provenance recording, connection label validation, round-trip persistence, dual-branch terminal flow shape, graph derivative resolution as a sibling of `vector_stores`, shared-set ambiguity handling, per-contributing-set access control metadata, library listing availability, and the set-level redacted derivatives REST route.

## ADDED Requirements

### Requirement: Data card records graph store derivative details
For a listed `graph_store` node in a flow run, the data card operator entry SHALL record a `derivative_store` with `name` from `provider`, `connection` from optional `connection` (`null` when omitted), `path` from `namespace`, `retrievable` true, and `resolution` containing strategy `contextual`, `merge_above`, and non-secret `embedding` (`provider`, `model_id`) or `null`. Credentials, URIs, database names, filesystem paths, and `embedding_provider_config` MUST NOT be recorded.

#### Scenario: File backend graph store with no connection configured
- **WHEN** a flow run contains a `graph_store` node with provider `file`, no `connection`, and namespace `kb_v1`
- **THEN** the data card operator entry has `derivative_store` with `name` `file`, `connection` `null`, `path` `kb_v1`, `retrievable` true, and resolution `merge_above` `0.88`, and filesystem storage paths are not recorded

#### Scenario: Neo4j backend graph store with named connection
- **WHEN** a flow run contains a `graph_store` node with provider `neo4j`, `connection` `neo4j-analytics`, namespace `contracts`, and `merge_above` `0.92`
- **THEN** the data card operator entry has `derivative_store` with `name` `neo4j`, `connection` `neo4j-analytics`, `path` `contracts`, `retrievable` true, and `resolution` with `merge_above` `0.92`, and database name is not recorded in the card

#### Scenario: Semantic resolution records embedding model
- **WHEN** a `graph_store` node configures `embedding_provider` `WatsonX` and `embedding_model` `ibm/slate-125m-english-rtrvr`
- **THEN** `derivative_store.resolution.embedding` records `provider` `watsonx` and `model_id` `ibm/slate-125m-english-rtrvr`, enabling retrieval to check the pair against the allowed embedding list

#### Scenario: Lexical-only resolution records null embedding
- **WHEN** a `graph_store` node configures no embedding provider or model for name resolution
- **THEN** `derivative_store.resolution.embedding` is `null`

#### Scenario: Vault reference in embedding provider omitted
- **WHEN** a `graph_store` node sets `embedding_provider` to a `vault://` reference
- **THEN** `derivative_store.resolution.embedding.provider` is `null` and the `vault://` reference never appears in the card

#### Scenario: Credentials, paths, and embedding config omitted
- **WHEN** a `graph_store` node configures `embedding_provider_config` or node connection credentials
- **THEN** none of those connection credentials, database names, filesystem paths, or `embedding_provider_config` objects appears in the data card operator entry

### Requirement: Graph store connection label validation
The optional `graph_store.connection` parameter SHALL match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` when set. Missing or `null` `connection` SHALL mean the default connection and record `null` in the card. Flow validation SHALL reject any non-matching explicit label without echoing the value. If validation is bypassed, the card builder SHALL omit that node's `derivative_store` instead of recording `null`.

#### Scenario: Valid connection label accepted
- **WHEN** a `graph_store` node sets `connection` to `neo4j-prod.eu_1`
- **THEN** flow validation passes and the card records `derivative_store.connection` as `neo4j-prod.eu_1`

#### Scenario: Missing or null connection records null
- **WHEN** a `graph_store` node omits `connection` or sets it to `null`
- **THEN** flow validation passes and the card records `derivative_store.connection` as `null`, not `"default"`

#### Scenario: Invalid connection label rejected without echoing value
- **WHEN** a `graph_store` node sets `connection` to a URL, a `${VAR}` placeholder, a `vault://` reference, or an empty string
- **THEN** flow validation fails with an error naming `connection` and does not echo the rejected value

#### Scenario: Invalid explicit label omitted when validation is bypassed
- **WHEN** a flow runs with `global_config.disable_validation` true and a `graph_store` node has an explicit `connection` that does not match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`
- **THEN** the card builder omits that node's `derivative_store` entry instead of recording `null`

### Requirement: Data card records knowledge graph extraction details
For an upstream `kg_extract` node in a flow run, the data card operator entry SHALL record `extraction` details with `provider` from `provider`, `model_id` from `model_name`, and `sources` listing unique fact-producing sources observed in the stored table's `kg_facts` column (`structure`, `open_llm`, `schema_llm`). If no facts are produced, `sources` SHALL be empty. Credentials and endpoint URLs MUST NOT be recorded.

#### Scenario: Extraction details recorded from table-backed sources
- **WHEN** an upstream `kg_extract` node uses provider `watsonx`, model `ibm/granite-13b-chat-v2`, and documents where structure and open LLM sources produced facts in the stored table
- **THEN** its operator entry in the data card carries `extraction` with `provider` `watsonx`, `model_id` `ibm/granite-13b-chat-v2`, and `sources` `["open_llm", "structure"]`

#### Scenario: Mixed classification sources recorded
- **WHEN** a run extracts facts from documents where structure, open LLM, and schema-guided LLM sources produced facts in the stored table
- **THEN** `sources` records the set of observed sources `["open_llm", "schema_llm", "structure"]`

#### Scenario: Zero facts produced yields empty sources
- **WHEN** an extraction node executes on documents but yields no facts in the stored table
- **THEN** `sources` records an empty list `[]`

#### Scenario: Extraction credentials omitted
- **WHEN** an upstream `kg_extract` node configuration contains `api_key` or `url`
- **THEN** those credentials and endpoint URLs are omitted from the data card

### Requirement: Graph fields survive card load and serialize
Because upstream data card loading ignores unknown keys and records only allowlisted operator types, the card schema SHALL define typed models for `DataCardGraphResolution`, `DataCardGraphEmbedding`, `DataCardExtractionDetails`, and the graph fields on `DataCardDerivativeStore` (`connection`, `resolution`, `retrievable`, `producing_extraction_node_ids`) and `DataCardOperator` (`extraction`), allowlisting `graph_store` and `kg_extract`.

#### Scenario: Graph and extraction fields round trip
- **WHEN** a data card containing a `graph_store` entry (`name`, `connection`, `path`, `retrievable`, `producing_extraction_node_ids`, `resolution` with `strategy`, `merge_above`, and `embedding`) and a `kg_extract` entry (`extraction` with `provider`, `model_id`, and `sources`) is serialized and loaded back
- **THEN** every graph and extraction field is present and equal after the round trip

#### Scenario: Vector-only or older card loads without graph fields
- **WHEN** a stored card omits `resolution`, `retrievable`, `producing_extraction_node_ids`, and `extraction`
- **THEN** loading succeeds with `resolution`, `retrievable`, and `extraction` set to `null`, `connection` preserved as `null` or its string value, and `producing_extraction_node_ids` set to `[]`

#### Scenario: Unknown keys ignored while allowlisted graph fields survive
- **WHEN** a card dictionary contains both allowlisted graph fields and an undocumented key
- **THEN** loading succeeds, the allowlisted graph fields survive serialization, and the undocumented key is dropped

#### Scenario: Data card response preserves typed graph fields
- **WHEN** `GET /api/v1/document-sets/{document_set_id}/data-card` returns a card containing graph and extraction operator entries
- **THEN** the serialized response preserves all allowlisted graph and extraction fields without dropping them

### Requirement: Micro-batch source provenance aggregation within a run
As a named exception to the upstream rule that recording the same job run replaces its entry, re-recording the same flow, job, and job run ID SHALL union `extraction.sources` per `kg_extract` `node_id` across sequential and concurrent micro-batches of that run while keeping original `executed_at` and summing document counts. A different job run SHALL NOT inherit an older run's sources.

#### Scenario: The replaced run keeps the union
- **WHEN** micro-batch 1 of a job run records `extraction.sources` `["open_llm", "structure"]` and micro-batch 2 of the same job run replaces the run entry with `["schema_llm"]`
- **THEN** the replaced run preserves the first recording's `executed_at`, sums the document counts, and keeps `extraction.sources` as `["open_llm", "schema_llm", "structure"]`

#### Scenario: Repeated and out-of-order batches maintain idempotent source set
- **WHEN** concurrent or out-of-order micro-batches of the same job run re-process documents
- **THEN** the accumulated `sources` set contains exactly the unique observed sources without duplication

#### Scenario: New job run starts with fresh sources
- **WHEN** a later job run of the same job records only `["structure"]` after an earlier run recorded `["open_llm", "structure"]`
- **THEN** the later run entry records `sources` as `["structure"]` only

### Requirement: Producing extraction association recorded via DAG edges
The data card builder SHALL record explicit producing extraction node identifiers in `producing_extraction_node_ids` on each `graph_store` entry by traversing upstream input edges in the flow definition. The list SHALL contain at most one identifier. If no producing extractor exists, `extraction` SHALL be `null`.

#### Scenario: Producer association recorded via DAG edges
- **WHEN** a flow definition connects `kg_extract` to `graph_store` via an input edge
- **THEN** the data card builder records the `kg_extract` node identifier in `producing_extraction_node_ids` as a single-element list for that `graph_store` entry

#### Scenario: Lexical-only graph store has empty producer list
- **WHEN** a flow contains a `graph_store` node with no upstream `kg_extract` ancestor
- **THEN** the lexical-only graph store derivative has `producing_extraction_node_ids` as an empty list and `extraction` set to `null`

#### Scenario: Single extractor feeding two sinks
- **WHEN** a flow connects one `kg_extract` node to two distinct `graph_store` sinks
- **THEN** both graph stores record that same extractor node identifier in their `producing_extraction_node_ids` lists

### Requirement: Flow validation limits knowledge graph extraction nodes
Flow validation SHALL reject any flow definition containing more than one `kg_extract` node during normal validation, emitting an error naming the offending node. A flow containing zero or one `kg_extract` node SHALL be accepted, including topologies where one extractor feeds multiple graph store sinks. Combining multiple extractors feeding one graph store is not supported in this version.

#### Scenario: Multiple extraction nodes in parallel or sequence rejected
- **WHEN** a flow definition contains two or more `kg_extract` nodes, whether in parallel, in sequence, or on separate branches
- **THEN** flow validation emits a validation error identifying that only one extraction node per flow is supported

#### Scenario: Single extraction node feeding multiple sinks accepted
- **WHEN** a flow definition connects a single `kg_extract` node to two distinct `graph_store` sinks
- **THEN** flow validation accepts the flow definition without errors

#### Scenario: Lexical flow with zero extraction nodes accepted
- **WHEN** a flow definition contains a `graph_store` node and zero `kg_extract` nodes
- **THEN** flow validation accepts the flow definition without errors

#### Scenario: Validation bypass preserved when disabled
- **WHEN** `global_config.disable_validation` is set to true on a flow definition
- **THEN** flow validation is skipped under existing engine configuration

### Requirement: Dual-branch terminal document set flow shape
When a pipeline has both vector and graph branches, it SHALL join them before a terminal `document_set` node via `MergeOperator` (`merge_type: "columns"`, `column_option: "inner_join"` on `id`). Row survival applies to unique IDs present in both branch outputs and is separate from sink write success. Existing merge rules apply unchanged. A `graph_store` placed after `document_set` SHALL NOT be recorded.

#### Scenario: Vector and graph branches merged for IDs present in both outputs
- **WHEN** branch A (`embeddings` -> `vectordb`) and branch B (`kg_extract` -> `graph_store`) join via column inner join on `id` before `document_set`
- **THEN** `document_set` receives one row per unique document ID present in both branch outputs, with combined schema columns and no duplicate rows

#### Scenario: Terminal document set captures all branch ancestors
- **WHEN** `document_set` is the terminal node following the column merge of vector and graph branches
- **THEN** the recorded data card's `operators` lists ancestors from both branches in topological order, including `embeddings`, `vectordb`, `kg_extract`, `graph_store`, and the merge node

#### Scenario: Graph store placed after document set is not recorded
- **WHEN** a flow places a `graph_store` node downstream of `document_set`
- **THEN** the recorded data card does not list that downstream `graph_store` node

#### Scenario: One-sided embedding or graph branch failure drops missing IDs
- **WHEN** one document fails in the embedding branch or graph branch so its ID is absent from that branch's output table while other documents succeed in both branches
- **THEN** only the unique document IDs present in both branch outputs survive the inner join to `document_set`, and the failed document is reported in execution failure metadata

#### Scenario: Vector write failure coexists with joined row and card ancestor
- **WHEN** `vectordb` fails to publish a document to the vector store while returning the pass-through row to the merge node
- **THEN** the joined row still reaches `document_set`, the data card still records the `vectordb` ancestor, and vector write failure is reported separately in execution metadata

#### Scenario: Graph write failure coexists with joined row and card ancestor
- **WHEN** `graph_store` fails to publish a document to the graph store while returning the pass-through row to the merge node
- **THEN** the joined row still reaches `document_set`, the data card still records the `graph_store` ancestor with static `retrievable` true, and graph write failure is reported separately in execution metadata

#### Scenario: Retry with micro-batching off updates failed sink
- **WHEN** a dual-branch run with `enable_micro_batching` false experiences a one-sided graph-write failure and is retried
- **THEN** surviving rows match IDs present in both branches, the retried graph write publishes the recovered revision without changing card identity, and execution metadata reports the retry outcome separately from row survival

#### Scenario: Retry with micro-batching on preserves idempotent run and source union
- **WHEN** a dual-branch run with `enable_micro_batching` true experiences a one-sided vector-write or graph-write failure in one batch and is retried
- **THEN** the card keeps one run entry with preserved `executed_at`, summed document counts for that run, and the union of `extraction.sources`, while sink failure and retry outcomes remain separate execution metadata

#### Scenario: Overlapping row merge fails at merge node
- **WHEN** a dual-branch flow joins parallel vector and graph branches processing identical document IDs using `merge_type: "rows"`
- **THEN** execution fails at the `merge` operator due to duplicate document ID collision

#### Scenario: Disjoint row merge succeeds
- **WHEN** a flow joins branches containing disjoint document IDs using `merge_type: "rows"` before `document_set`
- **THEN** the merge operator succeeds and passes the concatenated rows to `document_set`

### Requirement: Graph store derivative resolution from data card
The system SHALL resolve `graph_stores` as a sibling field of `vector_stores` directly on `DocumentSetDerivative` from the card's latest run per flow. Each resolved item SHALL contain `backend`, `connection` (`null` when omitted), `namespace`, `extraction`, `resolution` (including `strategy`, `merge_above`, and `embedding`), and static `retrievable` true.

#### Scenario: Graph store resolved from latest run as sibling of vector stores
- **WHEN** a document set's data card lists a flow whose newest run contains a `graph_store` operator entry
- **THEN** `DocumentSetDerivative.graph_stores` (a sibling of `vector_stores`) includes one item with `backend`, `connection`, `namespace`, `extraction`, `resolution`, and static `retrievable` true

#### Scenario: Two distinct graph sinks in two flows yield two entries
- **WHEN** two distinct flows write to distinct graph sinks in the same document set
- **THEN** the resolved `graph_stores` list contains two items

#### Scenario: Older run of same flow ignored
- **WHEN** a flow has an older run with graph namespace `v1` and a newer run with graph namespace `v2`
- **THEN** only namespace `v2` is present in the resolved `graph_stores`

#### Scenario: Missing data card yields empty list
- **WHEN** a document set has no data card or a card with no flows
- **THEN** resolved `graph_stores` is an empty list

### Requirement: Graph store de-duplication and newest wins
When multiple flows record graph stores with the same backend, connection label, and namespace, the resolver SHALL de-duplicate by `(backend, connection, namespace)` — treating `null` as its own distinct value — and return the occurrence from the run with the newest `executed_at`. Distinct graph stores from different flows SHALL be unioned.

#### Scenario: Duplicate connection and namespace resolves to newest run
- **WHEN** two distinct flows write to backend `neo4j`, `connection` `neo4j-prod`, and namespace `enterprise_kg`, and flow B ran after flow A
- **THEN** exactly one `graph_stores` item is returned, carrying the extraction and resolution settings of flow B

#### Scenario: Null connection and named connection stay distinct
- **WHEN** flow A writes backend `neo4j` namespace `finance` with `connection` `null` and flow B writes backend `neo4j` namespace `finance` with `connection` `neo4j-analytics`
- **THEN** both graph stores are returned, one with `connection` `null` and one with `connection` `neo4j-analytics`

#### Scenario: Distinct named connections for same backend and namespace stay distinct handles
- **WHEN** two flows or document sets share backend `neo4j` and namespace `knowledge_graph` with distinct connection labels `prod-cluster` and `staging-cluster`
- **THEN** resolution produces two distinct `graph_stores` entries preserving both connection labels without collapsing them

#### Scenario: Distinct namespaces both preserved
- **WHEN** flow A writes `neo4j` with `connection` `null` and namespace `finance`, and flow B writes `neo4j` with `connection` `null` and namespace `legal`
- **THEN** both graph stores are present in the resolved derivative

### Requirement: Cross-flow graph resolution conflicts
When multiple flows write to the same `(backend, connection, namespace)` with differing `merge_above` thresholds or differing extraction `model_id` values, the resolver SHALL record a conflict in `conflicts` with `provider` set to the backend name and `kind` set to `resolution_threshold` or `extraction_model`, omitting internal paths, namespaces, connections, and model IDs.

#### Scenario: Merge threshold conflict recorded
- **WHEN** two flows write to the same `(backend, connection, namespace)` with merge thresholds `0.88` and `0.95`
- **THEN** the resolver returns the newest configuration and records a conflict with provider `neo4j` and kind `resolution_threshold`

#### Scenario: Extraction model conflict recorded
- **WHEN** two flows write to the same `(backend, connection, namespace)` with extraction models `model-a` and `model-b`
- **THEN** the resolver returns the newest configuration and records a conflict with provider `neo4j` and kind `extraction_model`

#### Scenario: Concordant runs produce no conflict
- **WHEN** two flows write to the same `(backend, connection, namespace)` with identical thresholds and extraction models
- **THEN** no conflict is recorded for that graph store

### Requirement: Graph store extraction pairing from modeled association
The resolver SHALL pair each resolved `graph_store` with its extraction details strictly using `producing_extraction_node_ids` from the card. If the list is empty, `extraction` SHALL be `null`. When an extraction node is associated, `extraction` SHALL contain its provider, model identifier, and observed sources.

#### Scenario: Associated extraction details resolved from card
- **WHEN** a `graph_store` entry in the data card references an associated `kg_extract` node in `producing_extraction_node_ids`
- **THEN** the resolved graph store derivative's `extraction` field contains the provider, model identifier, and observed sources of that associated extractor

#### Scenario: Lexical graph store has null extraction
- **WHEN** a `graph_store` entry in the data card has an empty `producing_extraction_node_ids` list
- **THEN** the resolved graph store derivative has `extraction` set to `null`

### Requirement: Shared document set across multiple libraries
Because data cards carry no library-to-target binding, when `list_for_library` resolves a document set shared by two or more libraries that has two or more distinct `(backend, connection, namespace)` graph targets, it SHALL withhold those ambiguous targets from that library's `graph_stores` and emit `DerivativeConflict(provider=backend, kind="ambiguous_library_target")` without leaking namespaces, connections, or other library IDs.

#### Scenario: Shared set with two independently populated targets is withheld
- **WHEN** document set S belongs to library A and library B and resolves to two distinct graph targets (`neo4j` connection `lib-a` namespace `ns_a` and `neo4j` connection `lib-b` namespace `ns_b`)
- **THEN** `list_for_library` for library A and for library B each return `graph_stores: []` for set S and record a conflict with `provider` `neo4j` and `kind` `ambiguous_library_target` so retrieval reports incomplete coverage instead of querying the wrong library's graph

#### Scenario: Set-level resolution still returns all targets for shared set
- **WHEN** `get_for_document_set` is called directly for shared document set S with those two distinct graph targets
- **THEN** both graph store targets are returned because set-level resolution is not scoped to one library

#### Scenario: Shared set with single graph target returns target normally
- **WHEN** document set S belongs to library A and library B and resolves to exactly one `(backend, connection, namespace)` graph target
- **THEN** `list_for_library` returns that single target for both libraries with no `ambiguous_library_target` conflict

#### Scenario: Non-shared set with two graph targets returns both normally
- **WHEN** document set S belongs only to library A and resolves to two distinct `(backend, connection, namespace)` graph targets
- **THEN** `list_for_library` for library A returns both graph targets with no `ambiguous_library_target` conflict

### Requirement: Access control propagation per contributing document set
Access SHALL be evaluated per contributing document set, never per namespace. `protected` requires that set's current source `allowed_users` check, `unprotected` removes only that check, and `unknown` contributes nothing. Resolution SHALL output each set's `document_set_id`, `acl_state`, and `acl_protected` (`true` for `protected` and `unknown`, `false` for `unprotected`) without enumerating document IDs; document ID enumeration belongs to `add-graph-retrieval-tools`.

#### Scenario: Open and protected member sets sharing a namespace
- **WHEN** a library contains document set A (`propagate_source_acls: false`) and document set B (`propagate_source_acls: true`) writing to the same graph namespace
- **THEN** resolution outputs document set A with `acl_state: "unprotected"`, `acl_protected: false` and document set B with `acl_state: "protected"`, `acl_protected: true`, without enumerating document IDs

#### Scenario: Open and unknown member sets sharing a namespace
- **WHEN** a library contains document set A (`propagate_source_acls: false`) and document set C with unrecorded or `null` `propagate_source_acls`
- **THEN** resolution outputs document set A with `acl_state: "unprotected"` and document set C with `acl_state: "unknown"`, `acl_protected: true` (so set C contributes no graph evidence)

#### Scenario: Protected and unknown member sets sharing a namespace
- **WHEN** a library contains document set B (`propagate_source_acls: true`) and document set C with unrecorded or `null` `propagate_source_acls`
- **THEN** resolution outputs document set B with `acl_state: "protected"` and document set C with `acl_state: "unknown"` (so set C contributes no graph evidence)

#### Scenario: Entity and alias visibility requires visible source evidence
- **WHEN** an entity or alias occurs across both public and private documents in a shared namespace
- **THEN** an unauthorized caller can access the entity only through public evidence, and private aliases and facts remain hidden

### Requirement: Set derivatives REST API exposes graph stores
`GET /api/v1/document-sets/{document_set_id}/derivatives` SHALL require the `viewer` role and return a flat `DocumentSetDerivativesResponse` with `document_set_id`, `updated_at`, `vector_stores`, `graph_stores` (sibling of `vector_stores`, no wrapper object), `acl_state`, `acl_protected`, `purpose`, `summary`, `language`, and `conflicts`. Unknown IDs SHALL return 404 and malformed UUIDs 400. A library-level derivatives route is future work.

#### Scenario: Document set derivatives returns flat DTO with graph stores
- **WHEN** an authorized viewer calls `GET /api/v1/document-sets/{document_set_id}/derivatives` for a set with a recorded graph store
- **THEN** the response is 200 with top-level `vector_stores` and `graph_stores` lists, where each graph store item contains `backend`, `connection`, `namespace`, `extraction`, `resolution` (including `strategy`, `merge_above`, and `embedding`), and `retrievable`

#### Scenario: Empty graph stores for set without graph sinks
- **WHEN** a document set has only vector stores and no graph store sinks
- **THEN** top-level `graph_stores` is returned as an empty list

#### Scenario: Viewer role permitted
- **WHEN** a caller holding only the `viewer` role calls `GET /api/v1/document-sets/{document_set_id}/derivatives`
- **THEN** the response is 200

#### Scenario: Unknown document set returns 404
- **WHEN** `GET /api/v1/document-sets/{unknown_id}/derivatives` is called
- **THEN** the response is 404

#### Scenario: Malformed UUID returns 400
- **WHEN** `GET /api/v1/document-sets/not-a-uuid/derivatives` is called
- **THEN** the response is 400

### Requirement: Derivative response redaction for graph stores
REST API responses from `GET /api/v1/document-sets/{document_set_id}/derivatives` MUST NOT contain database URIs, passwords, tokens, API keys, hostnames, ports, usernames, database names, `embedding_provider_config`, or filesystem paths. DTOs SHALL expose only allowlisted metadata fields.

#### Scenario: Connection parameters and credentials omitted from REST response
- **WHEN** a graph store is backed by Neo4j with credentials configured on the writer node
- **THEN** neither the bolt URI, hostname, port, username, password, nor database name appears in the REST response

#### Scenario: Filesystem storage path omitted for file backend
- **WHEN** a graph store node with provider `file` and no `connection` configures a filesystem storage path
- **THEN** the REST response shows `backend` `file`, `connection` `null`, `retrievable` true, and the storage path is not returned

#### Scenario: Embedding provider configuration omitted while resolution model kept
- **WHEN** a graph store node configures `embedding_provider`, `embedding_model`, and an `embedding_provider_config` object
- **THEN** the REST response exposes `resolution.embedding` (`provider` and `model_id`) and omits `embedding_provider_config`

### Requirement: Derivative exposes connection identity for readers
Each resolved graph derivative SHALL carry `backend`, optional non-secret `connection` (`null` when omitted, never `"default"`), `namespace`, and `resolution.embedding` (`provider`, `model_id`, or `null`) for downstream readers without embedding connection values or reading flow definitions. Mapping `(backend, connection)` to `retrieval.graph_stores.<backend>.<connection>` is specified in `add-graph-retrieval-tools`.

#### Scenario: Derivative carries non-secret connection identity and resolution model
- **WHEN** a graph store derivative is resolved for a document set with backend `neo4j`, `connection` `analytics`, namespace `contracts`, and resolution embedding `watsonx` / `ibm/slate-125m-english-rtrvr`
- **THEN** the resolved item exposes `backend` `neo4j`, `connection` `analytics`, `namespace` `contracts`, and `resolution.embedding` with that provider and `model_id`, without connection credentials or flow definition lookups

#### Scenario: Omitted connection stays null for readers
- **WHEN** a recorded graph store entry has `connection` `null`
- **THEN** the resolved graph derivative carries `connection` `null` so readers map it to the `default` entry in server configuration

### Requirement: List document sets in a library
Pending modified delta of `backend/document-libraries-api` "List document sets in a library" (kept as added until upstream archives): `GET /api/v1/document-libraries/{library_id}/document-sets` SHALL return `DocumentSetsRetrieved` for all associated sets, or an empty list if none. Each entry SHALL report `is_derivative_available` (true when it resolves to at least one vector store or retrievable graph store, else false) and `propagate_source_acls` from the card, ignoring `metadata`.

#### Scenario: Document set metadata returned for each associated set
- **WHEN** `GET /api/v1/document-libraries/{library_id}/document-sets` is called for a library with associated sets
- **THEN** the response is 200 with full metadata for each document set including document counts

#### Scenario: Library with no associations returns empty array
- **WHEN** `GET /api/v1/document-libraries/{library_id}/document-sets` is called for a library with no sets
- **THEN** the response is 200 with an empty `document_sets` array

#### Scenario: documents field is null for sets with no stored documents
- **WHEN** `GET /api/v1/document-libraries/{library_id}/document-sets` includes a set with `total_documents = 0`
- **THEN** the `documents` field for that entry is `null`

#### Scenario: Unknown library returns 404
- **WHEN** `GET /api/v1/document-libraries/{unknown_id}/document-sets` is called
- **THEN** the response is 404

#### Scenario: Derivative availability from the card
- **WHEN** a listed document set resolves to at least one vector store or at least one retrievable graph store
- **THEN** its entry has `is_derivative_available` true, and false when it resolves to none

#### Scenario: Retrievable graph store sets member derivative availability to true
- **WHEN** a document set in a library has a retrievable graph store and no vector stores
- **THEN** `is_derivative_available` evaluates to true in the library member listing

#### Scenario: Shared set with withheld ambiguous graph targets reports unavailable
- **WHEN** a graph-only document set shared by two libraries has two ambiguous graph targets withheld by `list_for_library` and no vector stores
- **THEN** `is_derivative_available` evaluates to false in that library's member listing

#### Scenario: Metadata no longer decides availability
- **WHEN** a document set's user-owned `metadata` sets `is_derivative_available` to true and its card lists no vector stores or retrievable graph stores
- **THEN** its entry has `is_derivative_available` false

#### Scenario: ACL propagation from the card
- **WHEN** a listed document set's card has `propagate_source_acls` true or false
- **THEN** its entry reports that value

#### Scenario: Unrecorded ACL propagation is null
- **WHEN** a listed document set has no card, or a card with `propagate_source_acls` null, and its `metadata` holds a boolean `propagate_source_acls`
- **THEN** its entry reports `null` and the metadata value is ignored
