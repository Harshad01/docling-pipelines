# Graph Store Operator

## Purpose

Persist each document's structure and verified knowledge as one source-grounded graph revision, with safe replacement, document-local identity evidence and per-document failures.

## ADDED Requirements

### Requirement: Storage operator discovery

The system SHALL expose built-in `graph_store` with category `Storage` and owner `docpipe`. It SHALL own graph persistence and resolution; no separate `kg_resolve` operator or `Graph` category SHALL be introduced.

#### Scenario: List operators
- **WHEN** a user lists available operators
- **THEN** `graph_store` appears under `Storage`, and `kg_resolve` is not registered

### Requirement: Supported backends

The operator SHALL support `neo4j` and `file` through the same graph storage contract. The file backend SHALL work without a server or Neo4j driver. An unavailable configured provider SHALL fail validation with an actionable error and SHALL NOT silently select another provider.

#### Scenario: Local graph
- **WHEN** `provider=file` and a writable storage path are configured
- **THEN** graph persistence and reopening work without network access or the Neo4j driver

#### Scenario: Missing Neo4j dependency
- **WHEN** `provider=neo4j` but its optional driver is not installed
- **THEN** validation identifies the missing dependency and the installable graph extra

#### Scenario: Invalid provider configuration
- **WHEN** the provider is unknown or its required connection configuration is missing
- **THEN** validation reports the error before writing any document

### Requirement: Flow-node graph connection configuration

A `graph_store` node SHALL carry `provider`, `namespace`, `provider_config`, and optional `connection`. A non-null `connection` SHALL be a non-secret string matching `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`. Flow validation SHALL reject invalid labels without echoing them and require the provider's connection fields before graph access. The writer SHALL use node settings. Readers SHALL use the named server entry or the backend default for omitted or null `connection`.

#### Scenario: Neo4j provider configuration
- **WHEN** a graph-store node selects `neo4j`
- **THEN** its `provider_config` requires `uri`, `username`, and `password`, defaults `database` to `neo4j`, and accepts a `vault://` reference for the password

#### Scenario: Reject in-memory file graph
- **WHEN** a graph-store node selects `file` and configures `provider_config.storage_path` as `:memory:`
- **THEN** configuration validation rejects it because graph stores in this version must persist data

#### Scenario: File provider configuration
- **WHEN** a graph-store node selects `file`
- **THEN** its `provider_config` requires a persistent `storage_path`

#### Scenario: Omitted or null connection uses the backend default
- **WHEN** a graph-store node omits `connection` or sets it to null
- **THEN** the reader uses the selected backend's default server connection

#### Scenario: Invalid connection label
- **WHEN** a graph-store node sets `connection` to an empty string, a non-string value, or a string outside the label pattern such as a URI or a secret reference
- **THEN** flow validation rejects the node before graph access, identifies the `connection` key, and omits the rejected value from the error

#### Scenario: Node settings used by writer only
- **WHEN** a graph-store node sets a valid `connection` label and writes to its target database
- **THEN** the writer uses its own flow-node connection configuration, while readers resolve connections independently from the server entry for that label (readers are specified in `add-graph-retrieval-tools`)

#### Scenario: Distinct connection names preserve separate graphs
- **WHEN** two flows or libraries configure different connection names with the same backend and namespace
- **THEN** each writer targets its own database and readers route queries to the respective server configuration entry, keeping the graph handles distinct (readers are specified in `add-graph-retrieval-tools`)

### Requirement: Safe graph card identity

A data card `derivative_store` entry for `graph_store` SHALL expose backend `name`, the `connection` label or null if omitted or null on the node, and namespace as `path`. It SHALL NOT expose connection values or `embedding_provider_config`.

#### Scenario: Card records the label and no connection value
- **WHEN** a data card `derivative_store` entry is created for a `graph_store` node with a valid `connection` label
- **THEN** it records backend `name`, the configured label as `connection`, and namespace as `path`, with no URI, host, port, username, password, database, file path, or `embedding_provider_config`

#### Scenario: Card records a null connection for the default
- **WHEN** a data card `derivative_store` entry is created for a `graph_store` node that omits `connection` or sets it to null
- **THEN** it records `connection` as null

### Requirement: Sensitive connection credentials

Provider-specific graph connection schemas SHALL identify secret fields in `SECRET_FIELDS` and `secret_fields_by_provider`. The operator SHALL resolve `vault://` references only when connecting and SHALL redact connection values from logs and graph cards.

#### Scenario: Neo4j password is secret
- **WHEN** a Neo4j node declares its `provider_config.password`
- **THEN** its provider schema marks that field `sensitive`, lists it in `SECRET_FIELDS`, and the existing secret resolver resolves a `vault://` reference to the value passed to the graph adapter

#### Scenario: Connection values are redacted
- **WHEN** a connection attempt or graph write fails
- **THEN** logs and derivative cards contain no password, URI, host, username, database or filesystem path

### Requirement: Input table and lexical-only input

Input SHALL be a `pa.Table` with non-empty string `id` and `chunked_content`, either `list<struct>` or an upstream chunk-file reference. Chunks SHALL contain text `chunk: string` and unique `chunk_sequence_number: int64`; additive structure fields SHALL be accepted. An input with no KG columns SHALL write only the lexical layer. Partial KG columns SHALL be an error, not a lexical fallback.

#### Scenario: Existing chunker output
- **WHEN** a row has the existing chunker fields plus additive headings, source locations and native structure
- **THEN** the sink accepts the row without requiring the embeddings operator

#### Scenario: No extraction operator
- **WHEN** all four KG columns are absent and the chunk list is valid
- **THEN** the sink writes a lexical-only document revision

#### Scenario: Invalid document or chunk identity
- **WHEN** a row has an empty document ID, invalid chunk list, duplicate chunk identity or duplicate sequence number
- **THEN** that row is recorded as failed and no revision of that document is published

#### Scenario: Incomplete semantic schema
- **WHEN** only some of `kg_entities`, `kg_facts`, `kg_aliases`, `kg_chunk_status` are present
- **THEN** affected documents fail with a schema error and existing semantic content is preserved

### Requirement: Upstream memory-mapped chunk compatibility

The sink SHALL accept inline chunk lists or the upstream `chunked_content` memory-mapped file reference, resolving both to the same logical chunks without changing the returned table. Source chunk identity SHALL be `(document_id, chunk_sequence_number)`; native IDs SHALL remain provenance rather than namespace-encoded identity.

#### Scenario: Memory and memmap agree
- **WHEN** the same chunks arrive inline and through an upstream chunk file
- **THEN** both publish the same graph with the same source references and each returns its original table representation

#### Scenario: Missing chunk file
- **WHEN** one document's memory-mapped chunk file cannot be read
- **THEN** that document fails recoverably without replacing its old graph or preventing other documents from processing

### Requirement: Small validated configuration

Configuration SHALL expose provider, optional `connection`, required namespace, provider-specific graph `provider_config`, embedding provider/model/config and `merge_above`. Semantic resolution SHALL use shared provider schemas; lexical-only input SHALL need no embedding configuration or call. Graph connection settings on the node SHALL be used by the writer only, and lock waiting SHALL use an internal bound.

#### Scenario: Invalid numeric configuration
- **WHEN** the merge threshold is non-finite or outside `[0,1]`
- **THEN** validation rejects configuration before graph access

#### Scenario: Threshold uses the persisted key
- **WHEN** a flow configures entity resolution
- **THEN** the operator metadata, UI, samples, validation and card use the key `merge_above`

#### Scenario: No embedding configuration
- **WHEN** a lexical-only flow has no embedding provider or model
- **THEN** it runs without embedding calls, while a semantic flow lacking that configuration fails validation

#### Scenario: Embedding defaults and threshold bounds
- **WHEN** operator configuration omits `embedding_provider_config` or `merge_above`, or gives a non-finite/out-of-range threshold
- **THEN** provider config defaults to `{}`, threshold defaults to `0.88`, and invalid thresholds fail validation before graph access

#### Scenario: Provider config defaults and secret fields
- **WHEN** a semantic flow selects an embedding provider and omits `embedding_provider_config`
- **THEN** the operator applies the selected shared `LLMEmbeddingProviderConfig` or `WatsonxEmbeddingProviderConfig` defaults, publishes provider-specific fields and generated secret metadata, and passes the normalized mapping unchanged to `LLMAdapterFactory.create_embedding_adapter`

#### Scenario: Vault embedding secret and custom endpoint
- **WHEN** a semantic flow configures a supported custom embedding endpoint and a Vault reference for its secret field
- **THEN** existing secret handling resolves the reference before the adapter call, and logs redact secret values

### Requirement: Semantic input boundary

Semantic input SHALL use `kg_entities`, `kg_facts`, `kg_aliases` and `kg_chunk_status`, each a `list<struct>` from `kg_extract`. Entities use document-local IDs; fact roles refer to those IDs; facts and aliases reference source chunks by document and sequence. Literals and disposition flags SHALL remain distinct from entity references. Unflagged malformed or dangling references SHALL fail the document; explicitly flagged proposals SHALL remain excluded diagnostics.

#### Scenario: More than one extractor in a flow
- **WHEN** a flow contains two or more `kg_extract` nodes, whether sequential, parallel, or feeding separate sinks
- **THEN** normal flow validation rejects the flow and identifies the offending node; zero or one extractor is supported, while combining multiple extractors into one graph through a merge is future work

#### Scenario: Valid semantic row
- **WHEN** every entity role, source chunk and alias target resolves within the input document
- **THEN** the sink resolves local IDs and stores the supplied facts, literals, aliases and disposition state

#### Scenario: Dangling entity or source
- **WHEN** an unflagged fact names an absent entity ID or a chunk belonging to another document
- **THEN** the document fails without creating a placeholder entity or publishing any partial revision

#### Scenario: Explicitly flagged malformed proposal
- **WHEN** extraction marks a fact or alias flagged because its role, quote or target is invalid
- **THEN** the sink retains the proposal and reasons as excluded diagnostics without creating dangling edges, placeholder entities or usable grounding

### Requirement: Shared field-level semantic schema

The sink SHALL consume the producer's fixed Arrow records below, in the stated field order. `str` means string, `i64` means int64, `bool` means boolean, records mean struct and `list<T>` means list of T. `?` marks nullable fields. The five KG columns SHALL use the producer's exact types, including typed empty lists; the optional card SHALL remain unchanged pass-through data.

#### Scenario: Producer and sink share one Arrow fixture
- **WHEN** populated, empty or flagged producer payloads reach the sink
- **THEN** their fields match these records without adapter-specific conversion:

| Record | Fields |
|---|---|
| Evidence | `document_id: str`, `chunk_sequence_number: i64`, `quote: str`, `quote_start: i64?`, `quote_end: i64?`, `source_refs: list<str>` |
| Entity | `entity_id: str`, `name: str`, `entity_type: str?`, `evidence: list<Evidence>`, `party_roles: list<str>` |
| Role | `role: str`, `entity_id: str` |
| Fact | `fact_id: str`, `document_id: str`, `statement: str`, `predicate: str`, `roles: list<Role>`, `attributes_json: str`, `anchor_kind: str`, `anchor_id: str`, `sources: list<str>`, `evidence: list<Evidence>`, `disposition: str`, `flag_reasons: list<str>` |
| Alias | `document_id: str`, `entity_id: str?`, `short_name: str`, `full_name: str`, `evidence: Evidence`, `disposition: str`, `flag_reasons: list<str>` |
| Chunk outcome | `chunk_sequence_number: i64?`, `status: str`, `sources: list<str>`, `accepted_facts: i64`, `flagged_facts: i64`, `reason: str?` |
| Card | `kind: str?`, `title: str?`, `summary: str?`, `party_entity_ids: list<str>`, `date_fact_ids: list<str>`, `generated_text: bool` |

- **AND** columns are `kg_entities: list<Entity>`, `kg_facts: list<Fact>`, `kg_aliases: list<Alias>`, `kg_chunk_status: list<Chunk outcome>` and `kg_document_card: Card?`

#### Scenario: Conflicting source references
- **WHEN** a fact or alias document ID differs from its row, or evidence names another document or a nonexistent chunk sequence
- **THEN** the sink fails that document rather than attaching evidence to another source

### Requirement: Collision-safe literal and diagnostic attributes

The logical JSON in `attributes_json` SHALL keep producer literals separate from code-owned diagnostics.

#### Scenario: Literal fields do not collide with diagnostics
- **WHEN** `attributes_json` contains literals named `time`, `rejected_roles`, `value_checks`, `conflicting_proposals` and `diagnostics`, alongside root `time` and populated code-owned diagnostics
- **THEN** the object has exactly root `literals`, `time`, and `diagnostics`; the producer values remain under `literals`, root `time` keeps the source-text TIME value, and code-owned checks remain under `diagnostics`

### Requirement: Complete document status before publication

A semantic document SHALL publish only when every input chunk has a terminal successful extraction status, including an explicit valid-empty result. Failed, missing or incomplete statuses SHALL fail the document and preserve its prior graph. Flagged facts SHALL retain their flags and SHALL NOT be treated as extraction success failures solely because they are flagged.

#### Scenario: Failed chunk in an edited document
- **WHEN** nine chunks succeeded and one failed extraction
- **THEN** no replacement or done stamp is published and the document is reported as recoverably failed

#### Scenario: Successful empty extraction
- **WHEN** every chunk completed successfully but no entities or facts were found
- **THEN** the document publishes its lexical layer and removes facts from its previous revision

#### Scenario: Missing status
- **WHEN** a semantic document has no status for one input chunk
- **THEN** the sink reports incomplete extraction rather than treating the absence as no facts

### Requirement: Lexical graph and identity

Each published document SHALL have one document node, its ordered chunks and a next-chunk chain. Available heading paths SHALL produce document-local sections with parent and chunk membership relationships. Identity SHALL include the namespace and document; identical text in separate documents SHALL NOT collapse their chunks or sections. Supplied source IDs, locations and chunk text SHALL remain available for grounding.

#### Scenario: Repeated headings and ordered chunks
- **WHEN** three chunks have sequences 0, 1, 2 and heading paths `[Terms]`, `[Terms]`, `[Terms, Fees]`
- **THEN** the document has three chunks, two next links, two sections and a Fees-to-Terms parent relationship

#### Scenario: Same text in different documents
- **WHEN** two documents contain identical chunks and headings
- **THEN** their lexical nodes stay separate and their citations identify the correct source document

#### Scenario: Unstructured chunks
- **WHEN** chunks have no heading metadata
- **THEN** ordered chunks are stored without inventing sections or original-page coordinates

### Requirement: One document publication unit

Under the namespace writer lock the sink SHALL prepare the lexical layer, resolve identities, write semantic evidence and mark completion, in that order, as one atomic document publication. Readers SHALL see either the preceding complete revision or the replacement. New entity and alias writes SHALL participate in that unit. Completion SHALL certify committed persistence only.

#### Scenario: Semantic write fails after lexical preparation
- **WHEN** a backend error occurs after lexical writes but before fact persistence completes
- **THEN** readers retain the old complete revision, no new entities or aliases leak, and no new done stamp is visible

#### Scenario: First write fails
- **WHEN** persistence fails for a document that has no prior graph
- **THEN** no partial document or done stamp is visible and retry can write the complete document

### Requirement: Whole-document replacement and idempotence

Every edited input document SHALL replace all of its prior facts and lexical membership as one unit. Successful replacement SHALL retract removed chunks, sections, mentions, roles, source-scoped aliases and edges. Repeated successful input SHALL produce the same logical graph and entity assignments without duplicate evidence when the current documents and resolution inputs are unchanged. Chunk-level reuse SHALL NOT skip facts supplied in the replacement.

#### Scenario: Remove a mention and a heading
- **WHEN** an edit removes one entity mention, its fact and a section
- **THEN** those old relationships and that section are absent after publication, surviving identity links use current mentions, and unrelated source evidence is unchanged

#### Scenario: Insert failure during replacement
- **WHEN** the backend fails while inserting the replacement facts
- **THEN** the preceding document facts and connectivity remain intact

#### Scenario: Force ingest twice
- **WHEN** the same document is successfully written twice
- **THEN** entity assignments and graph node, fact and edge counts are unchanged, apart from operational timestamps

#### Scenario: Replace semantic content with lexical-only input
- **WHEN** a document previously containing facts is deliberately supplied without any KG columns
- **THEN** the published lexical-only revision removes its previous semantic evidence

### Requirement: Namespace writer serialization

Both backends SHALL serialize document mutations with a process-local lock keyed by store identity and namespace. Neo4j SHALL NOT imply a database lease or distributed lock. Resolution SHALL re-read committed candidates while holding that lock. Multi-process writers SHALL be unsupported. Lock timeout SHALL fail an upsert document without publishing it; cleanup lock failure SHALL follow fatal deletion handling.

#### Scenario: Two batches propose the same identity
- **WHEN** batches in one process both propose an entity with matching name and context
- **THEN** the later locked operation sees the earlier committed entity and does not create a duplicate

#### Scenario: Lock unavailable
- **WHEN** an input document cannot acquire the writer lock within 300 seconds
- **THEN** it is reported as failed and the rest of the input documents are still attempted

### Requirement: Producer-owned document-local identity

The sink SHALL trust `kg_extract` document-local entity IDs and role references. It SHALL map each local ID once to a namespace entity and SHALL NOT merge, split, retype or re-resolve identities within a document. Admission and same-document normalization SHALL remain producer responsibilities. Structural validation SHALL reject unflagged dangling references without creating entities for rejected names.

#### Scenario: Repeated local references
- **WHEN** several facts or aliases refer to the same producer-local entity ID
- **THEN** they all use its single local-to-namespace mapping without a second document-local identity decision

#### Scenario: Literal endpoint
- **WHEN** extraction keeps an amount or rejected name as a literal value
- **THEN** the sink preserves the value and creates no corresponding entity node

### Requirement: Unicode spaces are normalized before resolution

Name normalization for candidate selection SHALL treat every Unicode space character (such as no-break space U+00A0) as a space before collapsing whitespace and casefolding.

#### Scenario: Unicode spaces in a name
- **WHEN** one document names `General\u00a0Electric Capital` and another names `General Electric Capital`
- **THEN** both normalize to the same name and are compared as same-name candidates for context scoring

### Requirement: Contextual cross-document resolution

Across documents, exact case/whitespace-normalized names SHALL select candidates within the namespace. Context similarity SHALL use entity names, proposed types and accepted source quotes. Exactly one candidate at or above `merge_above` SHALL merge; none SHALL create a new entity; several SHALL create a separate entity with an ambiguity decision. Names alone SHALL NOT merge. Identifier/date/number contradiction heuristics SHALL be deferred.

#### Scenario: Concrete context scoring
- **WHEN** a local entity and a same-name candidate have accepted quoted evidence
- **THEN** each quote is embedded as `name + "\n" + (entity_type or "") + "\n" + quote`, and their score is the maximum cosine similarity between new and candidate quote vectors; flagged evidence contributes no vectors

#### Scenario: Homonyms across documents
- **WHEN** Washington is a person in one document and a city in another and their quoted contexts score below the merge threshold
- **THEN** resolution keeps distinct entities even though the normalized name matches

#### Scenario: Matching context
- **WHEN** two documents name the same organization and exactly one candidate's contextual evidence meets the configured merge threshold
- **THEN** their mentions link to the same namespace-local entity and retain separate source evidence

#### Scenario: Ambiguous candidates
- **WHEN** more than one candidate satisfies the merge rule
- **THEN** the new mention remains separate, its candidate IDs/scores and `AMBIGUOUS` decision are stored with its source mapping, and `resolution_ambiguities` increases

#### Scenario: No accepted context
- **WHEN** no accepted supporting quote exists for either side of a same-name candidate comparison
- **THEN** that comparison cannot authorize a merge and no name-only fallback runs

#### Scenario: Context provider failure or invalid vector
- **WHEN** the configured context embedding provider fails or returns non-finite, zero-norm or dimensionally invalid vectors
- **THEN** the document fails recoverably and no name-only fallback changes graph identity

### Requirement: Stable cross-document assignments and support

Resolution SHALL derive assignments for each affected name in fixed `(document_id, local_entity_id)` order and preserve IDs for the same memberships across input orders, batches and replay. It SHALL retain direct qualifying mention pairs with source references and revisions independently of assignments. Replacement and deletion SHALL invalidate affected support and update assignments atomically with the document mutation.

#### Scenario: Three same-name mentions replay in every order
- **WHEN** each backend, Neo4j and local file, receives three same-name mentions from three documents where the middle mention qualifies with each endpoint and the endpoints do not qualify with each other, and the fixture writes all six input orders and replays the unchanged documents
- **THEN** once all three documents are committed, every order and replay yields the same assignments and the same two direct qualifying links without duplicate evidence

### Requirement: Document-scoped alias evidence

Aliases SHALL retain their source document, source chunk and quote. The sink SHALL check only that both names occur in the quote, the source and target exist, and definitions do not conflict. An alias SHALL be usable only in its source document and visible scope, not as namespace-wide equivalence. Pronoun and other semantic admission checks SHALL remain in `kg_extract`; the sink SHALL add no language rules.

#### Scenario: Defined role in two contracts
- **WHEN** contract A defines Lessor as Acme and contract B defines Lessor as Globex
- **THEN** each alias resolves within its contract and it does not merge Acme with Globex

#### Scenario: Conflicting definition
- **WHEN** one document defines the same short name for two different full names
- **THEN** neither alias link is applied and the conflict is reported

#### Scenario: Private alias on an otherwise visible entity
- **WHEN** a visible entity has an alias sourced only from a document outside the caller's visible scope
- **THEN** that alias is neither returned nor used to match the entity for that caller

#### Scenario: Invalid alias evidence
- **WHEN** an unflagged alias quote omits a name or refers to a missing source chunk or target entity
- **THEN** the document fails validation and no unsupported alias is stored

#### Scenario: Flagged alias with no admitted target
- **WHEN** an alias has `disposition=flagged` and null `entity_id`
- **THEN** its proposed names, quote and reasons remain diagnostic data with no alias link and no storage-side pronoun classification

### Requirement: Source-scoped entity mentions

Each stored entity mention SHALL retain its source `document_id`, `chunk_sequence_number`, quote and nullable quote offsets from the entity's `evidence`, SHALL be removed together with its document on replacement or deletion, and SHALL be the only basis for reads of the entities mentioned in a chunk.

#### Scenario: Entity mentions keep their source chunk
- **WHEN** on each backend, Neo4j and local file, an entity in document A has accepted evidence in chunks 0 and 2
- **THEN** each stored mention keeps `document_id` A, its `chunk_sequence_number` and its quote offsets, and a read of the entities mentioned in chunk 2 returns that entity from its chunk 2 mention alone
- **AND** after A is replaced without the chunk 2 evidence, or deleted, that read no longer returns the entity

### Requirement: Grounded facts with roles

Facts SHALL retain statements, predicates, literals, disposition flags, ordered roles and source evidence. Every accepted fact SHALL be grounded to a current chunk and anchored to an entity or its document. Unflagged unresolved references SHALL fail the document; no placeholder `UNKNOWN` entity SHALL satisfy a role. Flagged proposals with invalid evidence SHALL remain diagnostic records without usable grounding or invalid role edges.

#### Scenario: Entity-connected fact
- **WHEN** an admitted seller and buyer occur in a verified fact
- **THEN** both roles connect through the fact to its source chunk and document

#### Scenario: Document-only observation
- **WHEN** a verified table observation has no admitted entity participant
- **THEN** its literals remain in a document-anchored fact with its original chunk grounding

#### Scenario: Flagged fact
- **WHEN** extraction supplies a fact with a disposition flag and reason
- **THEN** storage retains both and excludes that fact from ordinary usable-evidence projections, while diagnostic output identifies it

### Requirement: One document fact with all evidence

The sink SHALL preserve the producer's one-fact-per-case/whitespace-normalized-identical-statement contract within a document. Each fact SHALL retain its complete evidence list and source-name union, with grounding to every accepted supporting chunk. Facts in different documents and near-worded statements SHALL remain separate. Conflicting proposals and flags SHALL remain diagnostic; counts SHALL distinguish unique facts from per-chunk memberships.

#### Scenario: One statement supported by two chunks
- **WHEN** one fact carries quotes from two chunks of its document
- **THEN** storage writes one fact, two source groundings and both quotes, and counts that fact once in document totals

#### Scenario: Conflicting interpretation retained by extraction
- **WHEN** the producer flags a deduplicated fact and records conflicting roles or predicates in literal diagnostics
- **THEN** the sink preserves the single flagged fact, all evidence and the conflicting proposals without choosing an interpretation

#### Scenario: Unexpected duplicate producer facts
- **WHEN** two unflagged fact records in one document contain the same normalized statement
- **THEN** the document fails contract validation rather than silently merging or dropping a producer record

### Requirement: Source-supported graph connectivity

Usable entity paths SHALL traverse grounded, unflagged facts and their role relationships. Source-free binary entity edges SHALL NOT supply connectivity. Evidence removed by replacement or deletion SHALL no longer support mentions, search matches or paths. An entity with no current usable source evidence SHALL NOT be visible through ordinary evidence projections.

#### Scenario: No binary entity edges are created
- **WHEN** a document containing a relation is persisted
- **THEN** connectivity uses the fact and its ordered role edges, with no source-free binary entity edge

#### Scenario: Last supporting fact removed
- **WHEN** replacement removes the only fact and mention supporting an entity
- **THEN** ordinary evidence projections no longer expose that entity or the removed connectivity

### Requirement: Visible cross-document identity support

A cross-document identity join or grouping SHALL have direct qualifying support between the mentions it equates, from current sources visible to that caller. Shared stored entity IDs and chains through hidden mentions SHALL NOT supply that support.

#### Scenario: Three same-name mentions lose their bridge
- **WHEN** on either Neo4j or local file the middle mention in the three-mention fixture is deleted, its protected access is denied or revoked, or its contributing set has unknown ACL state
- **THEN** the endpoint mentions keep their own visible evidence and the same grouping and connectivity as a graph built without the middle mention, with no identity join between the endpoints

### Requirement: Library and document ACL scope

The sink SHALL store source-document `allowed_users` without widening it. Projections SHALL require a trusted contributing set, an explicit document allowlist and that set's ACL state. Protected filters by current source `allowed_users`, unprotected removes only the user check, and unknown contributes nothing. Entity names, aliases, identity support and every fact hop SHALL require visible source evidence. Missing protected ACLs SHALL fail closed.

#### Scenario: Protected source missing users
- **WHEN** ACL state is protected and a source document has missing, null or empty `allowed_users`
- **THEN** it grants no caller access through that document

#### Scenario: Open library subset
- **WHEN** ACL state is unprotected and the caller selects only documents A and B
- **THEN** evidence from C is excluded even if it shares the namespace and has no ACL restriction

#### Scenario: Unknown data-card state
- **WHEN** no trusted data-card ACL state is available
- **THEN** the graph is hidden rather than assuming it is open

#### Scenario: Mixed-set projection composition
- **WHEN** a retrieval caller combines contributions from an open set, an accessible protected set, an inaccessible protected set and a set with unknown ACL state
- **THEN** projection keeps the open and authorized protected sources, excludes the inaccessible protected sources, adds nothing from the unknown set, and does not widen any contribution's document allowlist

#### Scenario: Private intermediate hop
- **WHEN** a path would require a fact grounded only in a protected document unavailable to the caller
- **THEN** that hop and the path are excluded

### Requirement: Projection binds each grant to a source revision

The sink SHALL retain source revision identity when supplied by trusted provenance. Projection SHALL bind each grant to the same trusted set, source document and exact revision, including the current ACL for that contribution. If an authorized source's exact revision cannot be proved, it SHALL be unavailable with incomplete coverage.

#### Scenario: Same document ID carries different source revisions
- **WHEN** an open set contains one revision of a document and a protected set contains a different revision of that ID that the caller cannot access
- **THEN** the open grant permits only its own revision, the protected revision is excluded, and an unprovable or unavailable open revision yields incomplete coverage

### Requirement: Independent library graphs

Each library SHALL use its own configured namespace. Resolution, replacement and deletion SHALL remain within that namespace and SHALL NOT link identities across libraries at ingestion. The supported initial deployment SHALL use fixed colon-free namespace values and one active writer; unsupported namespace values SHALL fail validation.

#### Scenario: Same PDF in two libraries
- **WHEN** the same source document is processed into two distinct library namespaces
- **THEN** each library receives its own graph and deleting one library's document leaves the other intact

#### Scenario: Unsupported namespace
- **WHEN** a namespace is empty or contains a colon
- **THEN** configuration validation rejects it before graph access

### Requirement: Incremental source deletion

The sink SHALL consume upstream job-scoped soft-deleted IDs, including during an empty transform. It SHALL remove each deleted document's lexical nodes, facts, mentions, roles, aliases and completion state atomically without removing other documents' evidence. It SHALL honor `retain_deleted_docs` and SHALL NOT infer deletion from documents absent in a micro-batch. No lifecycle hook SHALL be required.

#### Scenario: Deletion-only run
- **WHEN** the input table is empty but upstream exposes a soft-deleted source document ID
- **THEN** the document's graph evidence and completion state are removed

#### Scenario: Retain deleted documents
- **WHEN** upstream retention is enabled and supplies no soft-deleted IDs
- **THEN** source absence alone causes no graph deletion

#### Scenario: Partial input batch
- **WHEN** a transform receives ten of a library's hundred documents and no deletion IDs
- **THEN** the other ninety documents are untouched

#### Scenario: Missing job context
- **WHEN** no job identity is available
- **THEN** cleanup does not infer global deletions from the input table

### Requirement: Deletion failure and reappearance

Deletion cleanup failure SHALL roll back the failing document's graph transaction, attempt to unmark all soft-deleted IDs for the job and raise `FlowExecutionFailedException`, making the run `FAILED`. This SHALL be a fatal cleanup failure, distinct from recoverable input-document upsert failures. Repeated deletion SHALL be idempotent; reappearance SHALL contain only new evidence.

#### Scenario: Backend fails during delete
- **WHEN** a backend deletion fails after preparation
- **THEN** the failing document's old graph remains intact, all job soft-delete marks are reverted, cleanup raises and the run is `FAILED`; deletion of earlier documents that already committed is not undone

#### Scenario: Delete then reappear
- **WHEN** a deleted document returns with the same ID and different facts
- **THEN** only the new facts and aliases are available and no historical edge is revived

#### Scenario: Two sinks see the same deleted ID
- **WHEN** the graph sink and another sink process the same upstream soft-deleted ID
- **THEN** the graph sink does not purge shared deletion metadata needed by the other sink

#### Scenario: Incremental rollback also fails
- **WHEN** graph deletion fails and undoing its upstream soft-delete mark also fails
- **THEN** rollback failure is logged safely and `FlowExecutionFailedException` still propagates, leaving the run `FAILED` and preventing successful finalization

#### Scenario: Same deletion reaches several batches
- **WHEN** later micro-batches repeat cleanup for a document already removed in this run
- **THEN** deletion is an idempotent no-op and only the first actual removal contributes to `documents_deleted`

### Requirement: Per-document failure metadata

The sink SHALL use base keys `documents_in_scope`, `processed_docs`, `failed_docs_count`, `failed_docs`, `skipped_docs_count`, `skipped_docs` and `node_status`. Input validation, resolution and upsert failures SHALL include document ID, name and sanitized reason and SHALL allow subsequent rows. Only committed input documents SHALL count as processed. Fatal source-deletion cleanup SHALL raise instead of returning `COMPLETED_WITH_ERRORS`.

#### Scenario: One write fails between successful writes
- **WHEN** A and C commit while B fails
- **THEN** processed count is 2, failed count is 1, B is listed and node status is `COMPLETED_WITH_ERRORS`

#### Scenario: All writes fail
- **WHEN** every document write fails
- **THEN** no document counts as processed, every failed ID is reported and the sink returns `COMPLETED_WITH_ERRORS` for orchestration to interpret

#### Scenario: Error contains a credential
- **WHEN** a backend exception includes connection credentials or a request body
- **THEN** the recorded failure and logs redact those sensitive details

### Requirement: Persistence diagnostics

Metadata SHALL include committed document, chunk, section, entity and unique-fact counts, replacement and actual-deletion counts, alias conflicts, flagged facts and resolution ambiguities, plus stage elapsed times. Rolled-back writes SHALL NOT increase committed counts. Detailed diagnostics SHALL remain in metadata rather than per-document summary logs.

#### Scenario: Rolled-back resolution
- **WHEN** entity resolution prepares new entities but the document commit fails
- **THEN** committed entity and document counts exclude those entities and stage diagnostics identify the failed document

### Requirement: One node summary count line

The node summary SHALL contain at most one count line. Stage counts, flagged proposals and document diagnostics SHALL remain accessible in execution metadata, without duplicate count lines or a per-document warning list. The upstream node's `low_quality_docs` count SHALL remain authoritative and SHALL NOT be recomputed by this sink.

#### Scenario: Several flagged documents
- **WHEN** a batch contains flagged facts
- **THEN** metadata contains detailed diagnostics and the node summary emits at most one count line

### Requirement: Per-chunk page grades pass through

Each chunk's page grades in `structure.pages` (`mean_grade`, `low_grade`, `mean_score`, `low_score`) SHALL pass through unchanged. The sink SHALL NOT recompute, threshold or fill them, and missing grades SHALL stay missing.

#### Scenario: Poor page grade
- **WHEN** a chunk's `structure.pages` entry has `low_grade` `poor` and another chunk has `null` grades
- **THEN** both values are unchanged in the returned table, and the sink adds no quality count, flag or skip

### Requirement: Pass-through output

`transform()` SHALL return `([table], metadata)` with the input table's row order, values, schema and schema metadata unchanged, including failed rows and all additive columns. It SHALL not add canonical IDs to the table. Downstream storage SHALL use execution failure metadata rather than interpreting pass-through rows as graph-write success.

#### Scenario: Document set follows graph store
- **WHEN** `document_set` depends on `graph_store`
- **THEN** it receives exactly the same table the sink received, and upstream execution retains failed IDs separately

#### Scenario: Empty input
- **WHEN** an empty typed table is transformed with no deletion work
- **THEN** the same empty schema is returned with zero processing counts and successful node status
