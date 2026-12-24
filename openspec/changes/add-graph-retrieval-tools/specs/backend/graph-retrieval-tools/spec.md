# Graph retrieval tools

## Purpose

Let the retrieval agent discover entities and follow short, source-backed relationships inside the caller's visible document library, with honest limits and citations.

## ADDED Requirements

### Requirement: Conditional graph tool availability
Native tool mode SHALL add only `find_entities`, `expand_entity`, `find_path`, `get_facts` and `get_chunk_context` when a current library has a retrievable graph derivative passing target checks, known ACL state and a mapped reachable connection whose namespace has at least one completed document authorized for the caller. Library description SHALL identify available graph targets without connection values. Existing retrieval modes and feature gates SHALL remain unchanged.

#### Scenario: Library contains an accessible graph
- **WHEN** the resolver returns a retrievable graph derivative that passes the target checks for a member set with known ACL state and its `connection` resolves to a mapped, reachable server connection whose namespace has at least one completed document authorized for the caller in the current scope
- **THEN** library description includes a run-scoped graph handle and the five tool schemas are available in tool mode

#### Scenario: Library contains no usable graph target
- **WHEN** no member set has a graph or every graph is non-retrievable, has unknown ACL state, has an unmapped connection label, is unreachable or has no completed document authorized for the caller in its target namespace
- **THEN** no graph tool schema or hidden graph handle is exposed and the baseline tools (`describe_library` and `vector_search`, with SQL tools disabled) remain available under their existing rules

#### Scenario: Interim route contract
- **WHEN** a caller submits and polls a graph-assisted agent query on the interim host
- **THEN** the routes, bodies, statuses, ownership and disabled, no-model and queue-full behavior are exactly those of the requirement “Interim agent submit and poll routes”, and the vector and advanced routes of the proposed retrieval stack are unchanged

#### Scenario: Plan mode in the full agent
- **WHEN** the full upstream agent is integrated (future integration; the interim host has no plan mode and no seven-tool suite) and its mode selector chooses plan mode
- **THEN** its behavior remains unchanged and the five native graph tools are not invoked

### Requirement: Reader resolves connection from server configuration
Readers SHALL map each graph derivative's `backend` and `connection` to server configuration under `retrieval.graph_stores.<backend>.<connection>` with credentials expanded through `resolve_env_var`. Omitted, null or explicit `"default"` `connection` SHALL resolve to `default`. An unmapped label SHALL mark the target unavailable with partial coverage and SHALL NEVER fall back to `default`. Readers SHALL NOT read flow definitions or depend on flow repositories for connections.

#### Scenario: Two libraries with different connection labels
- **WHEN** two libraries have graph derivatives configured with different connection labels for the same backend
- **THEN** each library receives a distinct run-scoped graph handle and its graph tools query and answer only from its own mapped database in server configuration

#### Scenario: Unmapped connection label is unavailable and does not reach default
- **WHEN** a graph derivative specifies a `connection` label that has no mapping under `retrieval.graph_stores.<backend>` in server configuration
- **THEN** that graph target is unavailable with bounded reason `unavailable`, graph coverage reports `incomplete: true` with reason `unavailable` and response status `partial`, and the query is never sent to `default`

#### Scenario: Omitted, null or explicit default connection resolves to default
- **WHEN** a graph derivative omits `connection`, sets it to null or sets it to `"default"`
- **THEN** the reader resolves the `default` connection entry for that backend in server configuration

#### Scenario: Flat backend configuration block read as default
- **WHEN** the server configuration specifies a flat configuration block under `retrieval.graph_stores.<backend>` rather than a map of connection labels
- **THEN** the reader interprets that block as the `default` connection entry for that backend

#### Scenario: Distinct connection labels preserve separate graph handles
- **WHEN** two document sets or libraries have graph derivatives with the same backend and namespace but different connection labels
- **THEN** each target receives a distinct run-scoped graph handle and queries route only to its respective mapped connection

#### Scenario: Credential resolution fails
- **WHEN** a mapped server connection contains a credential reference written as `${VAR}` whose variable is unset, so that `resolve_env_var` raises
- **THEN** that target is unavailable with reason `unavailable`, without exposing credentials or falling back to another connection; a credential written as a bare uppercase name is not a supported form, because `resolve_env_var` returns an unset bare name unchanged as a literal

#### Scenario: Connection values stay private
- **WHEN** graph tools resolve, query, trace or encounter errors against a server connection
- **THEN** cards, DTOs, tool arguments and outputs, traces, logs and public errors expose no URI, host, port, username, password, database, filesystem path or `embedding_provider_config`

### Requirement: Graph embedding models follow the retrieval allowlist
Before issuing a graph handle, the reader SHALL validate `resolution.embedding` against `retrieval.embeddings.allowed_models`. All five read tools SHALL remain lexical and exact. Rejection (including null model ID in non-null embedding) SHALL skip the target with note `embedding_model_not_allowed`, reason `unavailable` and status `partial`. Null `resolution.embedding` SHALL bypass allowlist checks.

#### Scenario: Allowed graph embedding model
- **WHEN** an otherwise eligible graph target's recorded model ID matches an exact entry or the `"*"` entry for its embedding provider, using `retrieval.embeddings.default_provider` if the recorded provider is null
- **THEN** the reader issues a graph handle and allows exact and lexical graph tool calls against that target

#### Scenario: Graph embedding model is not allowed
- **WHEN** the target's recorded model ID is not allowed for its effective provider, including when the provider has no allowlist entry or when `resolution.embedding` is non-null but has a null model ID
- **THEN** the reader issues no handle, makes no graph query or embedding call for that target and uses no alternate model or `default` connection. It records `embedding_model_not_allowed` in the existing retrieval notes without model or provider details. Graph coverage is incomplete with reason `unavailable`, the response status is `partial` and other eligible targets and standard retrieval continue.

#### Scenario: Lexical-only graph bypasses the allowlist
- **WHEN** an otherwise eligible graph target has null `resolution.embedding`, even with an empty allowlist
- **THEN** the reader issues a graph handle and permits lexical queries without an embedding call

### Requirement: Withheld shared graph targets report incomplete coverage
When the library resolver reports `ambiguous_library_target`, the reader SHALL issue no handles for the withheld targets. It SHALL report graph coverage reason `unavailable` and response status `partial` while continuing standard retrieval and queries on other eligible graph targets. The answer and trace SHALL omit details about other libraries and withheld targets. The usual target checks SHALL apply to single-target shared sets and non-shared sets.

#### Scenario: Ambiguous shared graph targets are withheld
- **WHEN** the library resolver withholds multiple graph targets for a shared document set and reports `ambiguous_library_target`
- **THEN** the reader issues no handles or graph queries for those targets. Graph coverage is incomplete with reason `unavailable` and the response status is `partial`. Other eligible targets and standard retrieval continue. The answer and trace disclose no other library or withheld target details.

#### Scenario: A shared set with one graph target remains usable
- **WHEN** the library resolver returns a single eligible graph target for a shared document set without an `ambiguous_library_target` conflict
- **THEN** the reader issues a handle and applies the usual membership and source ACL checks to graph queries

### Requirement: Persistence metadata is not live availability
`retrievable` SHALL remain card-level persistence metadata. Within its deadline and without adding settings or changing the card flag, the agent SHALL verify live reachability and at least one completed document authorized for the caller in the namespace before exposing handles. Unreachable or empty-namespace targets SHALL expose no handles or tool calls; standard retrieval and populated targets SHALL continue with `unavailable` coverage and `partial` status.

#### Scenario: Persistent store unreachable at initialization
- **WHEN** a derivative has `retrievable: true` but its mapped server connection fails the bounded initialization read
- **THEN** it keeps `retrievable: true`, the agent exposes no handle for that target and makes no tool call on it, the baseline tools (`describe_library` and `vector_search`, with SQL tools disabled) continue under their existing rules, and the response reports incomplete graph coverage without claiming the graph contains no answer

#### Scenario: Empty namespace at initialization
- **WHEN** a derivative has `retrievable: true` and its mapped server connection is reachable, but the bounded initialization read finds no completed document authorized for the caller in the target namespace
- **THEN** it keeps `retrievable: true`, the agent marks that handle `unavailable` with bounded reason `unavailable`, exposes no handle and makes no tool call on it, standard retrieval and any other reachable populated targets continue, and graph coverage reports `incomplete: true` with reason `unavailable` and response status `partial`

#### Scenario: Populated namespace at initialization
- **WHEN** an otherwise eligible derivative has `retrievable: true`, known ACL state and a mapped reachable server connection whose bounded initialization read finds at least one completed document authorized for the caller in the target namespace
- **THEN** `describe_library` exposes a run-scoped graph handle for that target and the graph tools can query it under the existing access, evidence and flag rules

#### Scenario: Foreign-only namespace occupancy at initialization
- **WHEN** a derivative has `retrievable: true` and its mapped server connection is reachable, but the namespace contains completed documents only from foreign libraries not authorized in the caller's scope
- **THEN** the reader detects no authorized completed documents, treats the handle as unavailable with reason `unavailable` and response status `partial`, and makes no tool call on it without disclosing foreign namespace occupancy

#### Scenario: Missing file backend store at initialization
- **WHEN** the mapped server configuration of a file graph derivative's connection names a `storage_path` (it comes from server configuration, because the derivative carries only the connection label and namespace) that does not exist or has no DuckDB file
- **THEN** the read-only probe does not create missing files or schemas, marks the handle `unavailable` with reason `unavailable` and response status `partial`, and makes no tool call on it

#### Scenario: Derivative recorded as non-retrievable
- **WHEN** the card records `retrievable: false` for a graph store and the real derivative resolver resolves the library
- **THEN** the resolver preserves the explicit `false` in the derivative, the reader skips that target at admission without probing storage or issuing a handle, and graph coverage reports `incomplete: true` with reason `unavailable` and response status `partial`

#### Scenario: Legacy card without a retrievable value
- **WHEN** the card records `retrievable` as absent or null for a graph store and the real derivative resolver resolves the library
- **THEN** the derivative has `retrievable: true` as before and the target goes through the normal admission and probe checks

#### Scenario: Store fails after availability check
- **WHEN** an initially reachable target fails during a graph call
- **THEN** the call follows the existing sanitized unavailable and incomplete-result behavior instead of retrying another store

### Requirement: Typed read-only calls
Graph tools SHALL be plain typed functions with schemas generated from type hints and Pydantic validation. Calls SHALL validate strictly before storage access, accept only bounded tool arguments and run-scoped graph handles, and reject unknown fields. The model SHALL NOT choose library identity, caller, ACL mode, namespace, connections or raw queries.

#### Scenario: Malformed arguments
- **WHEN** a call supplies a string for an integer limit, an excessive list, an unknown key or raw Cypher
- **THEN** validation returns a bounded tool error without opening storage or repairing the arguments silently

#### Scenario: Fabricated graph handle
- **WHEN** a call supplies a graph handle from another run or outside the current library
- **THEN** the tool returns generic unavailable without exposing target metadata or querying the foreign graph

### Requirement: Library membership on every read
Every lookup, expansion, path hop and source recovery SHALL require exact namespace membership and a trusted allowlist of source document IDs and revisions for each current library member set associated with that graph. An absent or unresolved allowlist SHALL deny access. Revalidation SHALL precede each call, synthesis and final evidence delivery; model-provided IDs SHALL only narrow scope.

#### Scenario: Another library shares the graph store
- **WHEN** a namespace includes documents A and B but the caller's library contains only A
- **THEN** every graph tool excludes B's facts, aliases, matches and connectivity, including when B's IDs are supplied directly

#### Scenario: Derivative resolution does not enumerate documents
- **WHEN** retrieval resolves a library's graph derivatives
- **THEN** `DerivativeResolverPort.list_for_library` supplies only contributing set identities, ACL states and graph metadata (unpaged), and `LibraryMembershipPort` separately enumerates current document IDs and revision identities (`id` and `content:<doc_id_hash>`, constructed from attachment `doc_id_hash` to match graph rows) using current set attachments as the ACL authority before graph access

#### Scenario: Membership removed during the run
- **WHEN** a document set is removed from the library after an earlier tool call
- **THEN** later calls reject its target and final evidence revalidation removes its earlier evidence before synthesis and delivery

#### Scenario: Membership cannot be established
- **WHEN** document membership lookup fails, a cap or the deadline is reached, a member set's attachment cannot be read, or only a partial inventory results
- **THEN** the whole graph target is unavailable (`unavailable`, partial coverage); no contribution is dropped silently, no partial inventory is used and the target never falls back to all namespace documents

#### Scenario: Library larger than the interim evaluation bound
- **WHEN** the interim evaluation host resolves a library with more than 20 member document sets or more than 2,000 documents in total
- **THEN** the graph target is unavailable (`unavailable`, partial coverage) before any graph call, because the eager unpaged resolver and the ID-only inventory are bounded only for that small-library scope, and production or large-library acceptance requires a bounded source-level enumeration that this change does not add

### Requirement: Source ACLs at every step
Access SHALL be evaluated per contributing document set, never per namespace. `protected` requires that set's current source `allowed_users` check, `unprotected` removes only that check, and `unknown` contributes nothing. Visible contributions SHALL be unioned without widening or narrowing another set's access. Empty or missing protected ACLs SHALL deny access. Entities and aliases SHALL require their own visible source evidence.

#### Scenario: Private alias on an otherwise visible entity
- **WHEN** an entity has public evidence but its alias occurs only in a denied source
- **THEN** the alias neither matches lookup nor appears in results or counts

#### Scenario: Private bridge
- **WHEN** two visible entities connect only through a fact in a denied document
- **THEN** the bridge cannot be traversed, returned or used to choose a path

#### Scenario: Missing allowed users
- **WHEN** a protected source has null or empty `allowed_users`
- **THEN** it contributes no entities, aliases, facts, paths or source text

#### Scenario: Unknown and open sources coexist
- **WHEN** an unprotected set and an unknown-state set share a namespace and contain different source documents
- **THEN** the unprotected set's evidence remains visible without a user filter, the unknown set contributes nothing, and neither changes the other's access

#### Scenario: Open and protected sets share a namespace
- **WHEN** an unprotected set without `allowed_users` and a protected set share a namespace, and the protected set has both caller-authorized and denied sources
- **THEN** all in-scope open sources and only the protected set's authorized sources contribute evidence; the protected set does not impose a namespace-wide user filter and the open set does not authorize protected sources

#### Scenario: Protected and unknown sets share a namespace
- **WHEN** a protected set with both caller-authorized and denied sources shares a namespace with an unknown-state set containing different documents
- **THEN** the protected set retains its own `allowed_users` checks, authorized sources remain visible, denied sources remain hidden, and the unknown set contributes nothing

#### Scenario: Empty protected ACL beside an open set
- **WHEN** a protected set has empty `allowed_users` on its sources and shares a namespace with an unprotected set containing different documents
- **THEN** open-set evidence remains visible, protected-set evidence remains hidden, and no protected alias or fact can supply lookup matches or path connectivity

### Requirement: Source grants bind to the served revision
Projection and hydration SHALL use the same trusted set, source document and exact served revision for each grant; a different revision SHALL NOT widen it. Each chunk that supplies evidence or is visited SHALL be proven only when its non-empty graph text exactly equals the chunk at that sequence read from the caller-authorised attachment row with the same `content:<doc_id_hash>`. Anything else SHALL be denied with `source_unavailable` and incomplete coverage.

#### Scenario: Open and protected sets hold different revisions of the same document ID
- **WHEN** an open set has one revision and a protected set has a denied revision of the same source ID, in either write order or after a failed refresh, even when they share a quote
- **THEN** only the exact open revision may supply graph results or source text, its unavailability makes coverage partial, and unrelated open evidence remains usable

#### Scenario: Re-chunked attachment under an unchanged content hash
- **WHEN** a member set's attachment holds the same document ID and the same `content:<doc_id_hash>` as the graph row but its chunk at a requested sequence has different text than the graph chunk
- **THEN** that set's grant does not prove the chunk, the chunk supplies no facts, entities, neighbours or source text, coverage reports `source_unavailable` with partial status, and a chunk whose text is identical at its sequence is still proved

#### Scenario: Same document ID and hash in two sets
- **WHEN** two member sets hold the same document ID and `content:<doc_id_hash>`, one with a chunk text equal to the graph chunk and one with a different text
- **THEN** only the set with equal text is a granting set for that chunk, its ACL state applies to it alone, and the other set contributes nothing and does not make the chunk unavailable for the first

#### Scenario: Same chunk text under two revisions
- **WHEN** two member sets hold the same document ID under different revisions, both with the same text at a sequence, and a fact was read from the second revision
- **THEN** only a grant for the second revision may supply its pages, document name and location, and the first revision never does

#### Scenario: Graph chunk has no text to compare
- **WHEN** a graph chunk's stored text is null or empty
- **THEN** the binding is denied with `source_unavailable` and partial coverage whatever the attachments hold, and no attachment or vector text is used in its place

#### Scenario: Sole eligible attachment
- **WHEN** exactly one member set holds the document ID with the same `content:<doc_id_hash>`, the caller is authorised for it and its chunk text at the sequence exactly equals the non-empty graph chunk text
- **THEN** the binding is proven for that set alone, each set grant is proven independently from its own authorised attachment, and no agreement between sets or other set's text is needed

#### Scenario: Open attachment beside a denied one
- **WHEN** an open set and a protected set that denies the caller hold the same document ID and `content:<doc_id_hash>`, and the open set's chunk text equals the graph chunk text
- **THEN** the open set proves its own grant, the text of the denied or unreadable set is never read, and the denied set neither supplies nor blocks the proof

#### Scenario: Source text stays the same after an ACL change
- **WHEN** a protected source's current ACL revokes the caller while its document ID, text and quote span stay unchanged
- **THEN** the old grant supplies no facts, names, aliases, identity support or hydrated text on the next read or final revalidation

### Requirement: Accepted current evidence only
All graph tools SHALL exclude flagged and ungrounded facts, rejected aliases, stale document revisions and source-free binary edges. Document-anchored accepted facts SHALL be retrievable by fact ID or owning document ID. Counts SHALL describe only visible usable evidence; exclusion or unavailable coverage SHALL NOT imply that extraction covered all source text.

#### Scenario: Flagged fact has a real quote
- **WHEN** a fact is flagged for an invalid role or value despite having a matching quote
- **THEN** graph tools do not return it or use it as a path edge

#### Scenario: Literal-only observation
- **WHEN** an accepted fact has a document anchor and valid chunk grounding but no entity role
- **THEN** `get_facts` can return it with citation evidence without inventing an entity

#### Scenario: Replaced or deleted evidence
- **WHEN** an earlier fact, alias or mention was removed by committed replacement or deletion
- **THEN** it cannot reappear in lookup, expansion, paths or final citation evidence

### Requirement: Entity lookup returns ambiguity
`find_entities` SHALL look up names and optional descriptive types over visible names and source-scoped aliases. It SHALL return bounded distinct candidates with opaque entity IDs, matching names, types and visible alias/source references. Ambiguous candidates SHALL remain separate; lookup SHALL NOT merge them or select an identity silently.

#### Scenario: Homonyms
- **WHEN** visible person and city entities have the same matching name
- **THEN** lookup returns both candidates unless a supplied type filter excludes one

#### Scenario: Document-local party alias
- **WHEN** two visible documents use `Lessor` for different parties
- **THEN** lookup returns both parties with each alias's own source document and does not assert global equivalence

#### Scenario: No matching visible name
- **WHEN** a bounded complete lookup finds no matching visible name or alias
- **THEN** the result has empty items and `incomplete: false` without describing hidden candidates

### Requirement: Expansion preserves roles and sources
`expand_entity` SHALL return bounded accepted facts involving the selected entity, preserving predicates, ordered roles, literal attributes and visible source references. An optional relation filter SHALL match stored predicates without invented synonyms. An unavailable entity SHALL produce a generic unavailable result.

#### Scenario: N-ary fact
- **WHEN** a fact relates a buyer, supplier and guarantor
- **THEN** expansion returns one fact with all ordered roles and their visible evidence rather than flattening it into unsupported binary claims

#### Scenario: Relation filter
- **WHEN** the caller supplies a predicate filter
- **THEN** only that stored predicate is returned and excluded predicates are not treated as evidence

#### Scenario: Hidden or unknown entity ID
- **WHEN** expansion receives an ID with no current visible support
- **THEN** it returns the same generic unavailable result for hidden and nonexistent entities

### Requirement: Paths use at most two visible facts
`find_path` SHALL search entity-to-fact-to-entity role connections inside the caller's visible graph, with at most two distinct facts per path. It SHALL preserve role direction without assuming causality, and return each fact's visible grounding. It SHALL NOT choose a global path and filter it afterward, reuse a fact as two hops or traverse literal/document anchors as entities.

#### Scenario: Hidden shortest path and visible alternative
- **WHEN** the global shortest path is private but a two-fact visible alternative exists within the search limits
- **THEN** search returns the visible alternative without the hidden path influencing path selection

#### Scenario: Two-fact connection
- **WHEN** A and B share fact `first_fact` and B and C share fact `second_fact`, both with visible accepted grounding
- **THEN** the result can return A, `first_fact`, B, `second_fact`, C with their roles and separate sources

#### Scenario: Path uses authorized facts from different sets
- **WHEN** one fact in an open set and another fact in a caller-authorized protected set have directly supported identity at their shared participant and form a two-fact path inside the same named store and namespace
- **THEN** search can return that path from the union of independently authorized contributions, with each fact's own exact document/chunk citations and neither set's ACL replacing the other's

#### Scenario: Only a longer connection exists
- **WHEN** no connection using at most two facts exists and the bounded search completes
- **THEN** empty paths mean only no visible path within two facts, without claiming global disconnection

#### Scenario: Binary edge without source fact
- **WHEN** A and C have a binary edge but no accepted grounded fact-role connection
- **THEN** that edge supplies no path

### Requirement: Visible identity joins and grouping
Lookup, expansion, traversal and returned entity IDs (including fact roles and entity anchors) SHALL use the same caller-visible grouping. A group SHALL require direct qualifying mention support, from sources authorized for the caller, between every pair of its members; otherwise members stay separate. Stored IDs and chains through hidden mentions SHALL NOT establish identity. The projected ID derives from the smallest member (design decision 5).

#### Scenario: Three same-name mentions with a hidden identity bridge
- **WHEN** on Neo4j and local file three same-name mentions are written in all six orders and replayed unchanged, the middle mention qualifies with each endpoint but the endpoints lack direct support, and the middle mention is denied, deleted, unknown or revoked
- **THEN** lookup, expansion and returned fact roles keep the visible endpoints separate and path search makes no join through the hidden mention, matching a build with only the two visible endpoints in every order and replay

#### Scenario: All three mentions visible without a clique
- **WHEN** three same-name mentions A, B and C in three authorized documents are all visible, A and B have direct support, B and C have direct support, A and C do not, on Neo4j and local file in all six input orders and unchanged replays
- **THEN** lookup, expansion, paths, fact roles and chunk context return three separate entities with projected IDs derived from A, from B and from C, no path joins A and C through B, and hiding, deleting or revoking B leaves A and C with those same two IDs

#### Scenario: All three mentions visible with a clique
- **WHEN** the same three mentions are visible and A and C also have direct support
- **THEN** they form one group with the projected ID derived from A, returned consistently by lookup, expansion, paths, fact roles and chunk context

#### Scenario: Support cannot be fully read
- **WHEN** the record budget or deadline ends before all support rows of a candidate group's members are read
- **THEN** the entities of that group are omitted rather than returned as singletons, a grounded fact with a required role on an omitted entity is not returned as a fact item (never with a null or unstable role), and the call reports `incomplete: true` with `candidate_limit` or `deadline`

#### Scenario: Scoring chunk of a support row fails the proof
- **WHEN** a support row joins two visible mentions, which counts only when the current source proof holds for both of its recorded scoring chunks, but one of them fails the chunk binding proof
- **THEN** that pair is unusable and joins nothing (no partial pair), another pair between the same entities whose two scoring chunks both pass the proof still connects them, coverage reports `source_unavailable`, and the result is the same in every input order

### Requirement: Facts retain citation identity
`get_facts` SHALL return accepted facts with statement, predicate, roles, attributes and source text for citation. Evidence SHALL retain `document_id`, `chunk_sequence_number`, quote, quote offsets and `source_refs`; citation enrichment SHALL add known pages from source structure, with missing pages null. Names and locations SHALL appear only from authorized source metadata.

#### Scenario: Fact has several supporting chunks
- **WHEN** one accepted fact has evidence in several chunks
- **THEN** it is returned once with separately identified visible evidence entries and their own page information

#### Scenario: Missing page information
- **WHEN** an authorized chunk has no original-page provenance
- **THEN** the citation keeps its document and chunk identity with null pages, without using sequence or `start_index` as a page number

#### Scenario: Mixed fact ID batch
- **WHEN** a batch contains visible, nonexistent and denied fact IDs
- **THEN** only visible facts are returned, omitted IDs share a generic unavailable indication and no hidden fact detail is disclosed

### Requirement: Bounded fact selection by document or fact IDs
`get_facts` SHALL accept exactly one selector, with the shapes of the requirement “Typed graph tool inputs and items”: a bounded list of opaque fact IDs or one owning `document_id`. Both selectors SHALL use the same scope and work limits. Hidden and nonexistent document IDs SHALL share the same generic unavailable result.

#### Scenario: Document-anchored fact discovered from an authorized document ID
- **WHEN** the agent requests facts for an authorized document ID and an accepted fact has a document anchor and no entity roles
- **THEN** `get_facts` can discover that fact and its exact citation under the existing caps without a preselected fact ID or entity

#### Scenario: Document selector is hidden, missing or capped
- **WHEN** `get_facts` receives a hidden or nonexistent document ID, or its bounded search of an authorized document reaches a cap
- **THEN** hidden and nonexistent IDs produce the same generic unavailable result, while a capped search returns complete visible items within its limits and reports incomplete coverage

#### Scenario: Both or neither fact selector supplied
- **WHEN** a call supplies both `fact_ids` and `document_id`, or supplies neither
- **THEN** validation rejects the call before storage access

### Requirement: Chunk-seeded graph read
`get_chunk_context` SHALL accept 1 to 10 chunk refs and `neighbors` from 0 to 2 (default 0). It SHALL visit each seed and up to `neighbors` chunks on each side through the stored chunk order of the seed's document and proved revision only. Each item SHALL be one visited chunk that contributes a new fact or entity, shaped as in “Typed graph tool inputs and items”, with entity IDs that `expand_entity` and `find_path` accept.

#### Scenario: Single seed chunk
- **WHEN** a call supplies one visible chunk ref with `neighbors` 0 and that chunk grounds two accepted facts and mentions one visible entity
- **THEN** the result has one item for that chunk with `seed: true`, both facts and their citation-ready evidence, the entity's projected ID that `expand_entity` and `find_path` accept, and `incomplete: false`

#### Scenario: Neighbours within the cap
- **WHEN** a visible seed is chunk 5 of a document with chunks 0 to 9 (or with gapped sequences such as 1, 3, 5, 8) and `neighbors` is 2
- **THEN** only the bounded preceding and succeeding chunks in stored sequence order of that document are visited; items appear in seed order and, within a seed's window, ascending sequence order; a fact or entity ID reached from two chunks is listed once, in the item of the first chunk that reaches it with its complete evidence list; and a visited chunk with nothing new yields no item

#### Scenario: Neighbours stop at a document edge
- **WHEN** a visible seed is the first or last chunk of its document and `neighbors` is 2
- **THEN** the walk visits only that document's existing chunks on the open side, never continues into another document's chunks, and coverage stays complete

#### Scenario: Neighbours stop at a revision change
- **WHEN** the seed's document is replaced, or its proved served revision changes, between reading the seed and reading a neighbour
- **THEN** the walk stops at that boundary, keeps no chunk, fact or entity from another revision, and reports `incomplete: true` with reason `source_unavailable`

#### Scenario: Over-cap or malformed chunk refs
- **WHEN** a call supplies an empty list or more than 10 chunk refs, a `neighbors` value below 0 or above 2, a ref missing `document_id` or `chunk_sequence_number`, or a ref with an extra key
- **THEN** validation rejects the call before storage access

### Requirement: Chunk-seeded reads keep the shared checks
Every visited chunk SHALL pass the membership, revision-bound grant, current ACL, accepted-evidence and source recovery rules of the other tools. Hidden and never-stored refs SHALL share the generic unavailable indication, never matched to similar text or a nearby chunk. A visible chunk that contributes nothing new SHALL add no item and leave coverage complete. Existing caps, deadline and reason codes SHALL apply.

#### Scenario: Hidden seed chunk
- **WHEN** a chunk ref names a document that is denied to the caller, outside the current library or in a set with unknown ACL state
- **THEN** the tool returns the same generic unavailable indication as for a chunk the graph never stored, with no facts, entities, source text or neighbouring chunks from that document

#### Scenario: Unknown seed chunk
- **WHEN** a chunk ref names a document the graph never extracted, or a chunk sequence that the stored document does not have
- **THEN** the ref gets the generic unavailable indication and no chunk with similar text or a nearby sequence is substituted

#### Scenario: Lexical-only seed chunk
- **WHEN** a visible seed chunk exists in the stored chunk order but grounds no accepted fact and has no visible mention, as in a lexical-only document
- **THEN** the result is `items: []` with `incomplete: false` and no error

#### Scenario: Mixed visible and hidden chunk batch
- **WHEN** one call supplies visible, hidden and never-stored chunk refs
- **THEN** only visible chunks and their neighbour windows produce items, the omitted refs share one generic unavailable indication, and no per-ref existence or access detail is disclosed

#### Scenario: Deadline or cap during a chunk-seeded read
- **WHEN** the call deadline, the candidate cap or the fact or entity result cap is reached before every window is visited
- **THEN** complete items already obtained remain, no fact or citation is cut into a fragment (a chunk item keeps its first whole facts up to the fact cap, so a first chunk with 51 eligible facts returns that item with 50 whole facts and the 51st listed nowhere), the result reports `incomplete: true` with `deadline`, `candidate_limit` or `result_limit`, and the coverage call entry names `get_chunk_context`

### Requirement: Exact authorized source recovery
Citation text SHALL be the attachment chunk whose binding is proven. A vector store MAY supply a chunk only by exact documented mapping, for a chunk whose binding is proven and under the same source grant and current ACL checks. Similarity search or matching quotes and spans SHALL NOT substitute for exact identity or revision proof. Unrecoverable sources SHALL be omitted from citations with incomplete coverage.

#### Scenario: Exact vector source available
- **WHEN** the binding of a chunk is proven and a configured vector mapping documenting document ID, original chunk sequence, revision and set scope resolves the exact document and chunk in the current revision
- **THEN** recovery returns only that authorized source and validates the stored quote against it

#### Scenario: Exactly mapped vector hit without attachment chunk
- **WHEN** a vector mapping resolves the exact document and chunk but the authorised attachment has no chunk at that sequence
- **THEN** the binding is unproven, the hit is not hydrated, the source is omitted from citations and coverage reports `source_unavailable` with partial status

#### Scenario: Vector identity or ACL mapping unavailable
- **WHEN** a protected vector store cannot filter `allowed_users` or no exact chunk mapping is known
- **THEN** that recovery path is unavailable and is never queried unfiltered or replaced by a nearest-neighbor hit

#### Scenario: Source changed
- **WHEN** the exact source is missing or its current text no longer contains the accepted quote at recoverable offsets
- **THEN** that evidence is unavailable, dependent unsupported facts/paths are omitted and the tool reports incomplete coverage

#### Scenario: Quote matches but revision cannot be proved
- **WHEN** recovered text matches the stored quote and span but the source adapter cannot prove the served revision under the granting set
- **THEN** the source is unavailable, omitted from citations, and reported as incomplete coverage

### Requirement: Bounded work has honest completeness
Each tool SHALL cap results, visible fan-out, candidates examined, elapsed time and output characters within the agent's remaining budget. Its typed result SHALL include `items`, `incomplete` and bounded reason codes. Any cap, timeout, backend failure or unavailable evidence SHALL make coverage incomplete; a capped empty result SHALL NOT mean no match or no path.

#### Scenario: Record budget is spent
- **WHEN** a call needs more than 50,000 graph record rows (one unit per document, chunk, local-entity, mention, alias, fact, role, grounding or support row fetched from the store, after the scope predicates, including a fetched row that then fails the source proof; rows the predicates hide are never fetched or charged; the membership inventory, source hydration and serialization are not charged)
- **THEN** it stops reading, returns only items whose rows were all read, and reports `incomplete: true` with `candidate_limit` and never a complete-empty result, while a call that finishes within 50,000 units is complete

#### Scenario: Item cap applies once per call and kind
- **WHEN** a call produces more than 50 entity items, 50 fact items or 20 paths, or `get_chunk_context` reaches more than 50 chunk items, 50 distinct facts or 50 distinct entity IDs across all its items
- **THEN** the combined result holds complete items up to the cap and reports `result_limit`; a chunk item that would pass the fact cap keeps its first whole facts up to the cap (a first chunk with 51 eligible facts returns 50 whole facts and the 51st fact is listed in no item)

#### Scenario: Fan-out cap before path discovery
- **WHEN** path search reaches its visible-neighbor cap before exhausting the search
- **THEN** it returns `incomplete: true` with a limit reason, even if no path was found

#### Scenario: Result or character cap
- **WHEN** a tool has more results or evidence than can fit
- **THEN** it returns complete typed items within the cap, sets `incomplete: true` and never cuts JSON, a role list or a citation into invalid fragments

#### Scenario: Timeout or backend failure
- **WHEN** a graph read or source recovery times out or fails
- **THEN** authorized complete results already obtained can remain, the failure is sanitized, coverage is incomplete and no unfiltered retry occurs

#### Scenario: Caller cancellation
- **WHEN** the run is cancelled or its remaining deadline expires
- **THEN** no further graph or recovery reads are scheduled and in-flight reads receive bounded cancellation or timeout handling

### Requirement: Agent consumes graph evidence under existing budgets
Graph calls SHALL use the existing bounded loop, paired tool-call results and synthesis reserve. Incomplete graph coverage SHALL set `QueryResponse.status` to `partial` and be disclosed in synthesis. Evidence SHALL stay within existing tool and synthesis character caps. Public traces SHALL contain only safe counts, verdicts and timing; citations SHALL resolve to revalidated retrieved sources.

#### Scenario: No call budget remains for exploration
- **WHEN** another graph exploration step would consume the synthesis reserve
- **THEN** exploration stops under the existing budget rules and the answer reports partial coverage

#### Scenario: Partial path search
- **WHEN** graph search returns incomplete with no paths
- **THEN** the answer describes the search limit rather than claiming that the entities are unrelated

#### Scenario: Citation invented by the model
- **WHEN** synthesis cites a document or chunk absent from the revalidated evidence ledger
- **THEN** the citation is rejected by the existing citation validation path

#### Scenario: Access revoked after synthesis
- **WHEN** a source or identity link used in synthesis loses authorization before final delivery
- **THEN** final revalidation removes the affected evidence and dependent paths, discards the generated answer, and delivers a deterministic summary of the remaining authorized evidence with partial status

#### Scenario: Safe public trace
- **WHEN** a graph tool returns source text and aliases
- **THEN** `additional_info.agent_trace`, logs and metric labels exclude raw arguments, entity names, aliases, document text and connection details

### Requirement: Revalidation compares whole evidence
A delivered fact SHALL hold at revalidation only when its source revision, statement, predicate, roles, attributes, anchor, sources and every evidence entry, with source text, pages, document name and location, equal those the model saw. A matching quote and offsets alone SHALL NOT keep it. A delivered chunk SHALL hold only while it still shows every entity ID it was delivered with.

#### Scenario: Text around an unchanged quote changes
- **WHEN** a delivered fact is read again with the same roles, anchor, quote and offsets but different source text, pages, attributes, statement or source revision
- **THEN** the fact is lost, the generated answer is discarded and the status is partial

#### Scenario: Unchanged evidence
- **WHEN** a delivered fact is read again and nothing about it changed
- **THEN** the fact holds and the answer is delivered

### Requirement: Typed public graph evidence
In the graph arm, `additional_info.graph_evidence` SHALL be a list of accepted facts with the fields below, unique by `(graph_id, fact_id)`. Every fact SHALL retain at least one current authorized evidence entry. All listed keys SHALL be present; nullable values SHALL serialize as null. These fields SHALL NOT introduce a new `ResultItem.source` value or require SQL/vector results for graph citations.

#### Scenario: Graph-only citation payload
- **WHEN** a completed agent response has graph facts and no SQL/vector results
- **THEN** `graph_evidence` contains fact objects with exactly these fields and the client can cite them independently of `results`:

| Field | Type | Meaning |
|---|---|---|
| `graph_id` | string | Opaque run-scoped graph handle. |
| `fact_id` | string | Opaque stored fact identity within that graph. |
| `document_id` | string | Source document owning the fact. |
| `statement` | string | Accepted fact statement. |
| `predicate` | string | Stored predicate without inferred synonyms. |
| `roles` | list of objects | Ordered roles, each with exactly `role: string` and `entity_id: string`. |
| `attributes_json` | string | Stored JSON-encoded envelope with exactly `literals`, `time` and `diagnostics`, preserved without flattening or overwriting. |
| `anchor_kind` | `entity` or `document` | Stored anchor kind. |
| `anchor_id` | string | Opaque entity or owning document anchor. |
| `sources` | list of `structure`, `open_llm` or `schema_llm` | Accepted extraction sources. |
| `evidence` | nonempty list of objects | Authorized source entries with the exact fields in the next scenario. |

#### Scenario: Citation entry with unknown pages
- **WHEN** a fact's current authorized source chunk has no native page provenance
- **THEN** its evidence entry contains exactly these fields, with `pages: null` rather than an invented page or an empty list:

| Field | Type | Meaning |
|---|---|---|
| `document_id` | string | Source document, matching the fact's owning document. |
| `chunk_sequence_number` | integer | Exact source chunk sequence identity. |
| `quote` | string | Verified quote from that chunk. |
| `quote_start` | integer or null | Original zero-based start offset in source chunk text. |
| `quote_end` | integer or null | Original exclusive end offset; null when unavailable. |
| `source_refs` | list of strings | Original source element or cell references. |
| `pages` | nonempty list of integers or null | Native source page numbers, in source order without duplicates; null when unavailable. |
| `source_text` | string | Recovered current source chunk text supporting the quote. |
| `document_name` | string or null | Authorized source name, null when unavailable. |
| `document_location` | string or null | Authorized source location, null when unavailable. |

#### Scenario: Several citations for one fact
- **WHEN** two current authorized chunks support the same stored fact
- **THEN** one fact object retains two independently identified evidence entries and each entry carries its own quote, offsets and nullable pages

### Requirement: Fact attribute envelope passes through unchanged
Returned facts SHALL preserve the complete logical `attributes_json` envelope: root `literals` object, `time` source-text string or null, and `diagnostics` object with `rejected_roles`, `value_checks` and `conflicting_proposals` arrays. Literal keys and ordered repeated values SHALL remain under `literals`; diagnostic data SHALL NOT overwrite or be promoted into literal fields. Flagged facts SHALL remain excluded.

#### Scenario: Literal and diagnostic names collide
- **WHEN** an otherwise eligible fact has literal fields named `time`, `rejected_roles`, `value_checks`, `conflicting_proposals` and `diagnostics`, alongside independent root time and code-owned diagnostic arrays
- **THEN** expansion, fact retrieval and public `graph_evidence` retain every literal, time value and diagnostic array unchanged in its original envelope location, while a flagged version remains excluded from ordinary evidence

### Requirement: Evidence indices remain stable under filtering
Original evidence order from extraction and storage and index semantics SHALL be preserved. If authorization, hydration or output trimming would shift a retained evidence entry's index or leave an indexed check without its source, the affected fact and dependent paths SHALL be omitted with incomplete coverage.

#### Scenario: Filtering would shift an evidence index or remove its source
- **WHEN** hydration, access revalidation or the output cap removes evidence entry 0 and a value check refers to entry 1, or removes entry 1 itself
- **THEN** the fact and every dependent path are omitted with partial coverage, while unaffected facts and their original evidence indices remain usable

### Requirement: Typed public graph coverage
In the graph arm, `additional_info.graph_coverage` SHALL contain exactly `incomplete: boolean`, `reasons: list<reason>` and `calls: list<call>`. A reason SHALL be one of the seven codes `result_limit`, `fanout_limit`, `candidate_limit`, `output_limit`, `deadline`, `unavailable` or `source_unavailable`. Each call SHALL contain exactly `graph_id`, `tool` (one of the five graph tool names), `incomplete` and `reasons`. Incomplete coverage SHALL set response status to `partial`.

#### Scenario: Partial graph-only response
- **WHEN** a `find_path` call for a graph handle hits a fan-out cap and yields no usable facts
- **THEN** `graph_evidence` is `[]`, coverage has `incomplete: true`, `reasons: ["fanout_limit"]` and a call entry naming that handle and `find_path` with the same incomplete flag and reason, and response status is `partial` without claiming no path

#### Scenario: Complete graph calls
- **WHEN** all graph calls complete without a cap, unavailable source or other incomplete condition
- **THEN** coverage has `incomplete: false`, `reasons: []` and one complete entry per call, whose tool is one of `find_entities`, `expand_entity`, `find_path`, `get_facts` or `get_chunk_context`

#### Scenario: Coverage aggregation and delivery trimming
- **WHEN** initialization finds an unavailable target, multiple graph calls have different incomplete reasons or final authorization checks or output limits remove evidence
- **THEN** coverage retains the ordered call entries, its top-level reasons are the de-duplicated union of initialization, call and final-delivery reasons in first-occurrence order, initialization failure uses `unavailable`, final-delivery removal uses `source_unavailable` or `output_limit`, and its incomplete flag cannot be cleared by a later successful call

#### Scenario: No graph tool invoked
- **WHEN** the graph arm runs without invoking any graph tool and without a graph availability failure
- **THEN** both graph fields are present as `graph_evidence: []` and `graph_coverage: {"incomplete": false, "reasons": [], "calls": []}`

#### Scenario: Baseline arm
- **WHEN** a run finishes in the baseline arm, where server wiring registers no graph tool
- **THEN** `additional_info` has no `graph_evidence` and no `graph_coverage` key (absent, not null) and still has `agent_trace` and `agent_budget`

#### Scenario: No graph calls after failed initialization
- **WHEN** every otherwise usable graph target fails its bounded availability check and no graph tool runs
- **THEN** the response includes `graph_evidence: []` and `graph_coverage: {"incomplete": true, "reasons": ["unavailable"], "calls": []}`, keeps the existing response envelope with status `partial` and exposes no target connection or hidden source details

### Requirement: Typed graph tool inputs and items
Selectors, chunk items and path items SHALL have exactly the shapes below, shared by both backends, the graph port and the dispatch layer, and frozen before the backends are implemented. Stored `sequence` and `chunk_sequence` map to `chunk_sequence_number`. Fact objects SHALL be `graph_evidence` entries with `graph_id` set to the call's handle.

#### Scenario: Selectors
- **WHEN** a tool or adapter selects facts or chunks
- **THEN** the inputs have exactly these shapes, and `get_facts` carries exactly one of `fact_ids` and `document_id`, which the graph port receives as the tagged choice `FactIds` or `DocumentId`:

| Selector | Fields |
|---|---|
| Fact-ID selector | `fact_ids`: list of 1 to 50 unique nonempty strings of at most 256 characters. |
| Document selector | `document_id`: one nonempty string of at most 256 characters. |
| Chunk reference | `document_id`: nonempty string of at most 256 characters; `chunk_sequence_number`: integer of 0 or more, not a boolean. |

#### Scenario: Chunk item
- **WHEN** `get_chunk_context` returns a visited chunk that contributes a new fact or entity
- **THEN** the item has exactly these fields:

| Field | Type | Meaning |
|---|---|---|
| `document_id` | string | Document of the visited chunk. |
| `chunk_sequence_number` | integer | Stored sequence of the visited chunk. |
| `seed` | boolean | True for a requested chunk reference, false for a neighbour. |
| `facts` | list of fact objects | Accepted facts first reached at this chunk, in ascending fact ID order, each with its complete evidence list; at most the remaining 50-fact cap, so a first chunk with 51 eligible facts lists its first 50 whole facts, the call reports `result_limit` and the 51st is listed in no item. |
| `entity_ids` | list of strings | Projected IDs of entities with a visible located mention in this chunk, not listed by an earlier item, in ascending ID order. |

#### Scenario: Path item
- **WHEN** `find_path` returns a path
- **THEN** the item has exactly `entity_ids`, a list of 2 or 3 projected IDs (start, optional intermediate, end), and `steps`, a list of 1 or 2 objects with exactly `from_entity_id`, `from_role`, `fact` (a fact object), `to_role` and `to_entity_id`, where the number of steps is one fewer than the number of entity IDs, consecutive steps share their joining entity ID, the facts are distinct, and paths are ordered by step count then by their fact IDs

### Requirement: Interim agent submit and poll routes
The interim evaluation host SHALL expose `POST /v2/retrieval/agent/search` and `GET /v2/retrieval/agent/search/result/{query_id}`, an interim addition because the proposed retrieval stack defines no agent routes. “As in retrieval-api” means `add-retrieval-service/specs/backend/retrieval-api/spec.md` and its job-queue design. Each route SHALL require the `viewer` role, and the graph arm SHALL be chosen only by server wiring.

#### Scenario: Tool-call capability
- **WHEN** the interim host runs the agent loop
- **THEN** it uses a minimal native tool-call capability that the host itself provides as a stand-in seam in its own droppable commit, because the existing chat adapter returns message text only and the proposed stack defers the tool-calling port

#### Scenario: Authentication
- **WHEN** a client calls either route without a valid token while authentication is enabled, or authentication is disabled
- **THEN** a missing or invalid token returns `401` with code `unauthorized` and starts nothing, and a disabled-authentication request is processed with the reserved local principal, as in retrieval-api

#### Scenario: Request body
- **WHEN** a client posts a request
- **THEN** the body fields are as follows, unknown fields are ignored (as in retrieval-api), and a request that breaks a rule returns `400` with code `invalid_request` and a generic body and starts no run (a framework validation failure is mapped to that `400`):

| Field | Type | Rule |
|---|---|---|
| `document_library_id` | string | Required, 1 to 256 characters, naming an existing library; an unknown library returns `404`. |
| `query` | string | Required, non-blank, 1 to 2,048 characters. |
| `search_config.limit` (alias `searchConfig.limit`) | integer | Optional, 1 to 100, default `retrieval.default_limit`; the maximum number of vector results. |

#### Scenario: Accepted and pending bodies
- **WHEN** a valid request is accepted, or its owner polls it before it finishes
- **THEN** the submit returns `202` and the poll returns `202`, both with exactly `{"query_id": "<uuid>", "status": "pending"}`

#### Scenario: Terminal body
- **WHEN** the owner polls a finished run
- **THEN** the route returns `200` with exactly these fields, whose `results` hold only vector items (source `vector`, hits with `document_id`, `text` and `score`, and `metadata.document_set_id`, as in retrieval-api) and never a graph source:

| Field | Type | Meaning |
|---|---|---|
| `request_id` | string | Equal to the `query_id` of the submit. |
| `generated_text` | string or null | The answer, null when none was produced. |
| `results` | list | Vector result items. |
| `status` | `success`, `partial` or `error` | `partial` whenever graph coverage is incomplete. |
| `execution_time` | integer | Whole milliseconds of the application run, excluding queue wait. |
| `additional_info` | object | Generic note codes (as in retrieval-api), always `agent_trace` and `agent_budget`, and `graph_evidence` and `graph_coverage` for the graph arm only; the baseline arm omits those two keys (absent, not null). |

#### Scenario: Trace and budget fields
- **WHEN** a run finishes
- **THEN** `additional_info.agent_trace` is a list in call order whose entries have exactly `step` (integer from 1), `tool` (one of `describe_library`, `vector_search`, the five graph tool names and the names of other tools that a dependent change adds to the agent), `item_count` (integer), `incomplete` (boolean) and `duration_ms` (integer), with no names, arguments or text, and `additional_info.agent_budget` has exactly `llm_calls`, `max_llm_calls`, `tool_calls`, `max_tool_calls`, `input_tokens`, `output_tokens`, `elapsed_ms` and `max_elapsed_ms`, all integers, where the maxima come from `retrieval.agent` settings with initial values of 8 LLM calls, 12 tool calls and 120,000 ms

#### Scenario: Error envelope
- **WHEN** a route returns an error
- **THEN** the body is the existing `ErrorResponse` of `api/dto/error_dto.py` with one `ErrorDetail` that carries the code below and a fixed generic message naming no model, provider, setting, host, path, credential or driver, and the host extends the existing `ErrorCode` list with `retrieval_disabled` and `queue_full` (`invalid_request`, `not_found`, `unauthorized` and `internal_error` already exist)

#### Scenario: Error statuses
- **WHEN** a request fails
- **THEN** its status and code are exactly these, and queue saturation affects only submits, so a poll never returns `503` for that reason:

| Case | Route | Status | Code |
|---|---|---|---|
| Missing or invalid token, authentication enabled | both | `401` | `unauthorized` |
| Body breaks a rule | submit | `400` | `invalid_request` |
| Unknown `document_library_id` | submit | `404` | `not_found` |
| `retrieval.enabled` or `retrieval.agent.enabled` is false, or no agent model is configured | both | `503` | `retrieval_disabled` |
| 100 jobs already pending | submit only | `503` | `queue_full` |
| Unknown, expired (finished more than 900 seconds ago) or other-owner `query_id` | poll | `404` | `not_found`, one identical generic body |
| Run failed or internal failure | poll | `500` | `internal_error`, generic body |

#### Scenario: Retention and concurrency
- **WHEN** jobs are submitted
- **THEN** at most 2,048 finished jobs are retained and at most 4 runs execute at once (`retrieval.agent.max_concurrent_runs`) while further jobs stay pending, as in retrieval-api

### Requirement: Matched graph-tool evaluation
Acceptance SHALL compare the same retrieval agent with graph tools disabled and enabled on the same repaired graph, documents, questions, model, embeddings, prompts and budgets. The comparison SHALL include hard multi-hop and unanswerable questions, answer/source correctness, limits, cost and latency, with three runs per arm and reported spread.

#### Scenario: Matched comparison
- **WHEN** the graph-tool acceptance evaluation runs
- **THEN** only availability of the five graph tools and their necessary tool descriptions differs between arms, and both arms use the same dataset seed, graph snapshot and budget configuration

#### Scenario: Unsupported improvement claim
- **WHEN** a comparison changes the graph, models, corpus or questions between arms or uses only one run
- **THEN** its result is not accepted as evidence that the graph tools improve retrieval
