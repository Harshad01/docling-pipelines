# Design

## Context

See [proposal.md](proposal.md) and [the behavioral contract](specs/backend/graph-retrieval-tools/spec.md). The upstream retrieval changes are proposals, not installed code: this checkout has neither `core/retrieval/` nor `core/assets/derivatives/`. Their specified names and shapes are integration contracts, not evidence of working implementations.

The current document-set storage port exposes `store`, `load`, `delete` and metrics, but no authorized document-ID projection or exact chunk lookup. `DocumentSetService.preview_data` loads the entire attachment before slicing; it is not a safe scalable membership implementation. The vector sink prepares chunk keys separately from document IDs. The graph-store proposal explicitly uses `(document_id, chunk_sequence_number)` and does not promise that a graph chunk ID equals a vector primary key. The extraction proposal supplies typed evidence and accepted/flagged disposition; structure preservation supplies original page provenance. These observations rule out deriving library scope from a namespace alone or guessing vector IDs.

## Goals / Non-Goals

**Goals:** Add five small read-only functions to the existing bounded tool loop. Keep access and source verification in services/ports so model choices cannot loosen them. Make incomplete coverage explicit and test both adapters with the same fixtures.

**Non-Goals:** See the proposal. In particular, this change adds no operator, Arrow transform, new agent runtime, public graph endpoint or ingestion configuration. Operator registration, empty-table schemas, README and flow acceptance remain owned by the three prerequisite operator changes; there is no operator modification to which those requirements would apply here. No frontend components, interactions, Redux actions or SCSS modules are introduced.

## Decisions

### 1. Compose with pending contracts explicitly

| Prerequisite | Contract consumed or addition made here |
|---|---|
| `add-document-set-data-card` | Keep `flows[].details.jobs[].runs[].operators[]` and `propagate_source_acls`; tools do not read or write the card. |
| `add-document-library-derivatives` | Use `DerivativeResolverPort.list_for_library(*, library_id, limit, offset)` and `get_for_document_set(*, document_set_id)`, its `acl_state` values `protected`, `unprotected`, `unknown`, and `acl_protected`. Preserve resolver paging, newest-run selection, union and de-dup rules. |
| `add-graph-derivative` | Consume `DocumentSetDerivative.graph_stores` with `backend`, `connection`, `namespace`, `extraction`, `resolution`, `retrievable`; skip non-retrievable entries. REST uses `derivative_stores.graph_stores`, but tools consume the domain port. `connection` is the nullable, non-secret connection label, mapped by readers to server configuration. `retrievable` is card-only persistence metadata, not a live availability result. Do not invent a metadata override or alternate discovery route. |
| `add-retrieval-service` | Extend `LocalRetrievalCatalogAdapter`'s `LibraryDescriptor`/`DocumentSetDescriptor` with resolved graph targets. Reuse `RetrievalACLPort`, the config factory and vector `column_mapping.{document_id,text,vector,sparse,allowed_users}` exactly. |
| Retrieval configuration (`add-retrieval-service`) | Graph connections use nested named connections (`retrieval.graph_stores.<backend>.<connection>`) like the vector stores; if the merged upstream vector config stays flat, the graph map is unchanged and only that comparison is dropped. Re-check against the merged upstream retrieval config before implementation. |
| `add-retrieval-sql-hardening` | Preserve SQL helper limits and allowlist behavior; do not use helpers as an authorization shortcut. |
| `add-retrieval-observability-eval` | Reuse safe tracing/event plumbing where available. This change does not add public event/metrics/evaluation routes. |
| `add-retrieval-agent` | Add five conditional native tools to its seven named tools, keeping mode selection, typed route DTOs, budget, paired `tool_call_id` responses, polling and cache policy. |
| Structure, extraction and graph-store changes | Reuse native page refs, evidence lists, document-local fact identity mapped to stored opaque IDs, accepted disposition and scoped graph evidence projection. |

The upstream agent requirement “Authorized read-only retrieval tools” says only seven tools and permits only filtered OpenSearch reads for protected sets. This capability is an explicit additive exception: a protected graph can be read only by adapters enforcing source ACLs inside every graph query. A file graph adapter may use its own parameterized DuckDB queries with that predicate; this grants no access to the five upstream document-table tools. `retrieval.sql.enabled` continues to disable those five tools, not graph-port operations. Protected citation hydration never uses those document-table tools. No new `ResultItem.source` enum value is assumed: upstream defines only `sql` and `vector`.

Before issuing handles, resolve connection settings for each eligible derivative from server configuration under `retrieval.graph_stores.<backend>.<connection>` and resolve credentials through the existing secret resolver. A flat configuration block for a backend is read as its `default` entry. If `connection` is omitted or null, resolve the `default` entry for that backend; if `connection` is mapped, use that connection; if `connection` has no mapping, that graph is unavailable (bounded reason `unavailable`, partial coverage) and is NEVER sent to `default`. The reader does not read flow definitions or depend on flow repositories for connections. An unmapped connection name, failed secret resolution, authentication/connectivity failure, timeout or an empty target namespace (no completed document) hides that target and marks generic `unavailable` coverage with response `partial`; reachable populated targets and the original seven tools continue under their existing rules. Without adding any new configuration setting, the bounded initialization read that `describe_library` already performs for each graph handle checks both connection reachability and that the target namespace has at least one completed document; if it has none, that handle is `unavailable` (bounded reason `unavailable`), no handle is exposed, coverage is partial and no tool call is made on it. If every graph target is unavailable, issue no graph handles or schemas. Never select another connection or default. A failure after initialization follows the same existing per-call incomplete behavior. Initialization work consumes the existing deadline rather than adding a second retry budget. `retrievable: true` says the recorded sink is persistent, so an unavailable server or empty namespace never changes that card-derived flag.

Before issuing a graph handle, use the vector allowlist check for `resolution.embedding`. A null provider uses `retrieval.embeddings.default_provider` for the recorded model ID. A null embedding skips the check. On rejection, skip the target and record `embedding_model_not_allowed` in the existing retrieval notes. Use `unavailable` for graph coverage and `partial` for response status. Keep model names, provider settings and credentials out of tool output, traces and errors.

Treat the library resolver's `ambiguous_library_target` conflict as an unavailable initialization outcome. Issue no handle for a withheld target. Return partial coverage and continue standard retrieval and other eligible graph targets. The answer and trace omit cross-library and withheld target details.

### 2. DDD boundaries and the smallest seams

- **Domain:** Plain dataclasses for bounded graph results, source identities, trusted visibility scope and port methods. No Pydantic, driver or framework imports. Reuse graph-store's scoped evidence projection and domain models instead of creating another graph repository.
- **Application:** `core/retrieval/agent/tool_graph.py` holds the five functions and delegates bounded graph operations to the graph port. Scope construction, source hydration and evidence validation belong to retrieval application services, not the tool loop or prompts. No concrete adapters are imported here.
- **Ports:** Extend the existing graph port's scoped read interface for name lookup, entity facts, bounded role paths, fact batches and chunk-seeded reads by exact chunk identity and stored chunk order. Use the retrieval `LibraryMembershipPort` for current set document-ID enumeration and the narrow source-read port for exact chunk reads, since neither existing retrieval/vector contracts nor the storage port promises these operations. Derivative resolution supplies set identity and ACL state, never a document-ID inventory. Its calls take trusted scope, source identity and remaining deadline, never a model-authored path/query. Return completeness with every bounded read.
- **Adapters:** Neo4j/file implement identical read contracts using parameterized queries and exact namespace filters. A source adapter reads only ID/revision membership from document-set storage and exact chunks via existing storage/memmap helpers; vector adapters can implement exact mapped-key hydration where verified. Protected reads apply source ACLs before any text leaves an adapter. Retrieval factories receive connection settings resolved from server configuration under `retrieval.graph_stores.<backend>.<connection>` and the existing secret resolver; application services do not import concrete adapters. Existing agent settings still come from `DocpipeConfigLoader.get(key="retrieval")`.
- **API:** Existing routes accept/return their existing DTOs. New typed tool payloads stay inside the agent/evidence path; route handlers never return new domain objects directly.

The narrow membership and text-read ports are necessary: using `preview_data`, `read_document` or an unrestricted SQL helper would bypass the upstream protected-set policy or load all document content merely to derive scope. It is not a general query API. There is no graph registry/plugin framework, second LLM adapter or provider-specific tool loop. Retain the existing provider-neutral tool-calling bridge; its plain LiteLLM integration is sufficient for model tool calls.

### 3. Typed callable surface and results

Bind authenticated caller, library, catalog, budget and ports server-side when creating the functions; these dependencies are absent from generated schemas. All arguments are keyword-only. Generate schemas using Pydantic `TypeAdapter`/strict validation of the typed function signatures and outputs, rejecting extra keys rather than maintaining handwritten duplicate schemas.

| Tool | Model-visible arguments | Result items |
|---|---|---|
| `find_entities` | `graph_id: str`, `name: str`, `entity_type: str | None = None`, `limit: int = 20` | Distinct entities with opaque `entity_id`, visible name/type, matched scoped aliases and visible source references. |
| `expand_entity` | `graph_id: str`, `entity_id: str`, `relation: str | None = None`, `limit: int = 20` | Accepted facts with ordered roles and citation-ready evidence. |
| `find_path` | `graph_id: str`, `start_entity_id: str`, `end_entity_id: str`, `limit: int = 5` | Paths containing entity IDs, ordered fact/role steps and citation-ready evidence for each fact. |
| `get_facts` | `graph_id: str`, `fact_ids: list[str] \| None = None`, `document_id: str \| None = None` | Accepted facts, including document-anchored observations, and citation-ready evidence. |
| `get_chunk_context` | `graph_id: str`, `chunks: list[ChunkRef]` (each exactly `document_id: str`, `chunk_sequence_number: int`), `neighbors: int = 0` | Visited chunks with their accepted facts, citation-ready evidence and mentioned entity IDs (decision 8). |

`graph_id` is an opaque run-scoped handle issued by `describe_library`; it maps to `(backend, connection, namespace, contributing member sets)`. Connection settings are resolved from server configuration `retrieval.graph_stores.<backend>.<connection>` with credentials expanded through the existing secret resolver (a flat backend block is read as its `default` entry; an omitted or null `connection` resolves to `default`). An unmapped `connection` makes the target unavailable (bounded reason `unavailable`, partial coverage) and is NEVER sent to `default`. Graphs with the same backend and namespace but different connection names remain distinct handles and each queries only its own graph. Neo4j uses the mapped entry's `database` (default `neo4j`); file uses its configured persistent `storage_path`. The writer node settings in the flow and the server entry for the same connection name must point to the same database; during initialization, `describe_library`'s bounded read checks that the target namespace has at least one completed document (marking it `unavailable` with partial coverage and making no tool call on it when empty). This catches a wrong or empty database, not a different database that has the same namespace. Two libraries on different databases use two connection names and each query only their own graph. URIs, hosts, ports, usernames, passwords, databases, filesystem storage paths and `embedding_provider_config` remain strictly absent from cards, derivative DTOs, tool arguments and outputs, traces, logs and public errors. A caller querying a library receives only authorized answers and evidence, never connection values. Entity/fact IDs are opaque and target-bound; never parse namespace delimiters. Sources retain `document_id`, `chunk_sequence_number`, `quote`, nullable `quote_start`/`quote_end`, and `source_refs` exactly as extraction defines them. Add nullable `pages` from native source provenance, not from synthetic `start_index`. Preserve each document-local fact once with all visible evidence entries and its stored predicate, ordered roles and `attributes_json`; do not summarize away n-ary roles. Preserve the complete logical attribute envelope unchanged: root `literals`, root source-text `time` or null, and root `diagnostics` with `rejected_roles`, `value_checks` and `conflicting_proposals` arrays. Literal keys with those same names stay under `literals`, repeated literal values retain input order, and code-owned diagnostics never replace literals. Eligibility filtering still excludes flagged facts.

Each callable returns a typed envelope `{items, incomplete, reasons}`. Bounded reason codes are `result_limit`, `fanout_limit`, `candidate_limit`, `output_limit`, `deadline`, `unavailable`, `source_unavailable`. Do not return exception text or arbitrary diagnostics. Bad arguments produce a paired validation error; unknown/hidden target IDs share the same generic unavailable result. A mixed fact batch returns usable items with one generic unavailable indication, without per-hidden-ID existence details.

`get_facts` requires exactly one selector before storage access. Preserve existing fact ID calls; the alternate selector takes one nonempty `document_id` and returns accepted facts owned by that authorized document in stable fact-ID order under the same limits. A hidden document and a missing document share the generic unavailable result. This discovers document-anchored facts that entity lookup, expansion and paths cannot reach without a fact ID.

Name matching uses Unicode casefold/whitespace normalization and literal substring matching on visible names/accepted aliases, with exact normalized type filtering when provided. It uses no fuzzy identity merge, vocabulary or inferred synonyms. Relation filters match stored predicates exactly. Stable ID ordering breaks ties; paths sort by fact count then their opaque IDs. Identical endpoints yield no zero-fact assertion; return a bounded validation error requiring distinct endpoints.

### 4. Trusted membership and visibility

Before each call, resolve current library membership and the contributing retrievable `graph_stores` derivatives; page the resolver rather than assuming its first page contains every member. Obtain current document IDs and revision identities through retrieval's `LibraryMembershipPort`, paired with the resolver's per-set identity and ACL state, not from data cards, model text, graph inventory or vector search. Each graph scope retains `(member_set_id, acl_state, allowed_document_revisions)` contributions. A source is usable only if a current known-state member contribution contains that exact source revision and grants visibility. Failure to resolve membership disables the affected contribution and marks incomplete; never query an unresolved superset.

Access is decided per contributing document set, never by collapsing ACL states for a namespace. Evaluate each contribution's membership and current user predicate independently, then union the authorized source revisions. Carry the granting set, document and revision through projection, hydration and final delivery. An open set grants only its own revision of a shared document ID; it never disables another set's source user check. Protected or unknown sets never impose their restrictions on the open set. Apply this rule to names, aliases, facts and every source used to form a path.

The shared adapter fixture uses different source documents in each contributing set and covers this matrix for all five tools on both backends:

| Contributions sharing a namespace | Expected usable evidence |
|---|---|
| Open plus protected with authorized and denied sources | Open sources remain visible without `allowed_users`; protected sources pass their own caller check or remain hidden. |
| Open plus unknown | Open sources remain visible; unknown sources contribute nothing. |
| Protected plus unknown | Protected sources retain their own caller checks; unknown sources neither widen nor narrow access. |
| Open plus protected with empty `allowed_users` | Open sources remain visible; protected sources, aliases and path bridges remain hidden. |

Membership enumeration is bounded by the same deadline/candidate budget; it returns IDs/revision identities only. Each graph query receives this required allowlist and the caller. `protected` checks the contributing set's current `allowed_users` via the same principal semantics as `RetrievalACLPort`; a cached graph ACL cannot supply the grant and absent users deny. `unprotected` removes the user check only. `unknown` contributes nothing. Filter before matching aliases, projection, neighbor selection, counts or limits. Check alias/name evidence on its own source even if the merged entity has other public support. Project only names and types supported by visible evidence, not a private canonical label attached to a shared entity.

Do not cache cross-caller graph results. Revalidate the evidence ledger immediately before synthesis and again before delivering the final response. If membership, revision or ACL changed, discard affected evidence, identity joins and dependent paths. If revalidation invalidates evidence or a join after synthesis, discard generated text and use a deterministic summary of the remaining authorized evidence with partial status. Already observed tool text cannot be recalled from a model invocation; this rule prevents later calls or delivered answers from retaining revoked sources, without claiming atomic revocation across a whole request.

### 5. Bounded visible-graph traversal

Search only Entity -> role -> Fact -> role -> Entity connections with accepted, currently grounded facts. Role labels retain direction; a co-occurrence path is not itself a new causal predicate. Traverse one fact, then at most one more distinct fact. Track distinct entity/fact IDs to avoid cycles and duplicate paths. An n-ary fact counts once regardless of the number of roles. Document/literal anchors never become intermediary entities.

Push exact namespace, membership, source ACL and accepted/grounded predicates into each expansion query. Apply the same conditions to both endpoints and the intermediate entity's supporting evidence. Never call an unrestricted shortest-path routine and redact its answer. No path search joins graph handles; resolving two IDs from different handles returns unavailable. The supported two-fact search still allows evidence from different visible documents and contributing sets inside one named store and namespace. The adapter fixture includes an open-set fact followed by an independently caller-authorized protected-set fact, each with its own source citation; per-contribution projections compose without a namespace-wide ACL override.

Form caller-visible groups from authorized current mentions and their direct qualifying links, after unioning the independently authorized sources. Use a fixed source and local-entity order. Group a mention only when one group has direct support to every member; keep it separate if support is missing or ambiguous. Use the same projection for lookup, expansion, traversal and returned entity IDs, carrying the supporting source revisions in the evidence ledger. A stored merged ID cannot connect two facts by itself. Include identity checks in the existing call limits and omit unverified joins when a limit is reached.

Use internal initial caps rather than new user configuration: 50 entity/fact results (requested default 20), 20 paths (default 5), 50 requested fact IDs, 10 chunk refs with `neighbors` from 0 to 2, 100 visible neighboring facts per expansion, 1,000 candidate fact/role records across the entire call, and 5 seconds for the whole call including scope and hydration. Nonempty strings are limited to 256 characters for IDs/type/relation and 512 for name. Use one extra visible item to detect result/fan-out overflow, bounded by the remaining candidate budget. Count every fact-role record examined rather than only returned paths. Reaching a scan cap conservatively marks incomplete even if the next item is unknown.

Deadline is `min(5 seconds, agent remaining time)`. Every port read, lock wait and hydration uses the remaining time; drivers receive transaction/statement timeouts and cancellation. Do not leave blocking calls running without bounds in a thread after an outer async timeout. Initial caps require representative latency measurements, not a claim of production performance. Reuse `max_tool_result_chars` (default 8,000) and the 30,000-character total synthesis cap. Trim whole result/evidence entries, not serialized JSON fragments; drop paths whose supporting facts no longer fit and set incomplete. A complete empty result proves only absence within the visible accepted graph and the two-fact depth bound.

### 6. Citation recovery and agent evidence

Prefer current graph chunk text when its exact revision is proved under the granting set. Otherwise ask the exact source port for the same set, document, chunk sequence and revision. Use stored document-set chunk records, including upstream memmap helpers, before a vector exact fetch. Vector hydration requires a verified identity mapping; `column_mapping.document_id` is the document key, not automatically a chunk primary key. Apply upstream null defaults for `text` and `document_id` only; `allowed_users` still has no default. Protected vector recovery is OpenSearch-only with its mapped ACL filter, preserving upstream Milvus/Weaviate restrictions.

Require proof of the same current source revision and granting set for both graph text and recovered text. If proof is missing, omit the source and report `source_unavailable`, even if the quote and span match. Check quotes against the proved chunk with the extraction contract's whitespace-only matching. Keep original source offsets and text. Read no original URI supplied by tool arguments. Do not use a stored quote alone as a recovered chunk or substitute a nearby vector hit. Omit a fact with no recoverable visible source and any path that loses a fact. Missing pages stay null; bounding boxes use only native coordinate provenance.

Feed these facts/passages into the agent's bounded evidence ledger before they reach synthesis. Map graph facts to their real source chunks for the existing document-ID citation guard and additionally validate chunk references. Keep `QueryResponse` fields `request_id`, `generated_text`, `results`, `status`, `execution_time`, `additional_info`; use additive typed `additional_info.graph_evidence` and `additional_info.graph_coverage` to carry citation-ready graph evidence and safe incomplete/reason summaries, not a fabricated `ResultItem.source="graph"`. Existing SQL/vector `results` items are unchanged. Apply the same output caps and final authorization revalidation to these additional fields. Public `agent_trace`/`agent_budget` keep their upstream names; traces contain tool name, counts, incomplete verdict and duration, never names/arguments/text.

The exact public fields and types are fixed by the capability's “Typed public graph evidence” and “Typed public graph coverage” requirements. API Pydantic DTOs and explicit mappers serialize the plain domain records into those shapes; consumers do not infer citations from `results`. Every listed key is required, including nullable fields. Deduplicate facts by `(graph_id, fact_id)`, preserve ordered roles and evidence order within the existing caps, and omit facts whose evidence list becomes empty. If filtering or trimming would shift a retained evidence index or leave a value check without its indexed source, omit the whole fact and dependent paths and report `source_unavailable` or `output_limit` as appropriate. `pages` is a nonempty native-page list or null, never a guessed sequence or empty placeholder.

Coverage has top-level `incomplete`, `reasons` and `calls`; each ordered call entry has `graph_id`, `tool`, `incomplete` and `reasons`. Tool names are exactly the five callable names. Reasons use the existing seven-code enum. Aggregate initialization, call and delivery reasons by first occurrence, retaining incomplete outcomes even when later calls succeed; final delivery adds `source_unavailable` for removed stale/revoked sources or `output_limit` for trimming. Any unavailable initialization target or incomplete call or delivery condition sets aggregate incomplete and response `status: "partial"`. Known access denials are excluded from the visible scope, not counted as scan failures or exposed as hidden-source diagnostics. If no graph tool runs and no availability failure occurs, both fields can be absent; if present, use an empty evidence list and complete coverage with empty reasons/calls. Failed initialization instead emits empty evidence and incomplete coverage with `reasons: ["unavailable"]` and `calls: []`, without exposing failed target handles.

Use this typed serialization fixture for a graph-only partial response; the fact remains citable even though a later path call is incomplete:

```json
{
  "status": "partial",
  "results": [],
  "additional_info": {
    "graph_evidence": [{
      "graph_id": "graph-target",
      "fact_id": "fact-accepted",
      "document_id": "document-open",
      "statement": "Acme supplies Northwind.",
      "predicate": "supplies",
      "roles": [
        {"role": "supplier", "entity_id": "entity-supplier"},
        {"role": "buyer", "entity_id": "entity-buyer"}
      ],
      "attributes_json": "{\"literals\":{},\"time\":null,\"diagnostics\":{\"rejected_roles\":[],\"value_checks\":[],\"conflicting_proposals\":[]}}",
      "anchor_kind": "entity",
      "anchor_id": "entity-supplier",
      "sources": ["open_llm"],
      "evidence": [{
        "document_id": "document-open",
        "chunk_sequence_number": 0,
        "quote": "Acme supplies Northwind.",
        "quote_start": 0,
        "quote_end": 24,
        "source_refs": [],
        "pages": null,
        "source_text": "Acme supplies Northwind.",
        "document_name": null,
        "document_location": null
      }]
    }],
    "graph_coverage": {
      "incomplete": true,
      "reasons": ["fanout_limit"],
      "calls": [
        {"graph_id": "graph-target", "tool": "get_facts", "incomplete": false, "reasons": []},
        {"graph_id": "graph-target", "tool": "find_path", "incomplete": true, "reasons": ["fanout_limit"]}
      ]
    }
  }
}
```

This fixture shows the relevant response fields, not a replacement for required upstream envelope fields. Pair it with cases containing multiple evidence entries with native pages, empty evidence after source loss, complete empty coverage, and aggregate output trimming.

Prompts live in files near the agent's existing prompts. They explain the five tools, that chunk refs `(document_id, chunk_sequence_number)` from vector hits may seed `get_chunk_context`, fact-role paths, ambiguous names, source citation, and the difference between no visible bounded path and incomplete search. Prompts do not perform access control. No question-word lists, document-type patches, extra reasoning model or hidden unbudgeted exploration is introduced. Keep existing synthesis-call reserve, native tool result pairing, error budgets and opt-in gates.

### 7. Acceptance and documentation

Use one backend contract fixture covering public, protected, unknown and foreign-library documents; ambiguous scoped aliases; n-ary facts; document-anchored facts; hidden shortest paths; visible alternatives; stale/flagged/ungrounded evidence; high fan-out; missing source text and source revisions. Run it against file and Neo4j. Unit tests mock ports and the LLM; integration tests exercise real query predicates and transaction timeouts. Route tests use upstream submit/poll ownership and disabled/concurrency outcomes, not new graph routes.

Include the four shared-namespace contribution combinations above, asserting both visible open/authorized sources and absent denied/unknown sources through each tool and final citation hydration. Add a representative large-library membership inventory case to the existing bound measurements. Exercise safe trace redaction through adapter exceptions and generic error paths as well as successful output, including connection settings and secret values. Verify two libraries with different connection names each answer from their own database, while an unmapped connection name reports `unavailable` with partial coverage and does not fall back to `default`, and secret-resolution failures report `unavailable` without fallback. Include the literal/diagnostic collision envelope through extraction, storage, tools and public `graph_evidence`, with literal fields named `time`, `rejected_roles`, `value_checks`, `conflicting_proposals` and `diagnostics` preserved beside independent root time and diagnostic arrays. Round-trip the pinned graph evidence/coverage fixture through API DTOs, including graph-only citations, null pages and partial coverage; no third `ResultItem.source` value is accepted.

Matched evaluation uses one repaired graph snapshot and the same retrieval agent/configuration in both arms. Disable only the five graph tools in the baseline. Use the same deterministic hard multi-hop, cross-document and unanswerable question sets, model/embedding choices, prompts except necessary tool descriptions, budgets and seeds. Run three times per arm, report mean/spread, answer and source correctness, incomplete rates, LLM calls/tokens, elapsed time and graph calls. A one-run gain is not an acceptance claim. Keep private corpora and evaluation tooling outside this repository; store only sanitized summaries and replay fixtures suitable for contributors. The shared existing acceptance condition is no answer/source quality regression; do not invent an unmeasured gain threshold.

Document tool arguments, conditional availability, protected graph exception, named server connection lookup, source recovery, depth/completeness limits and examples in the retrieval guide, using uppercase document filenames and relative links. Update the existing retrieval configuration reference to explain server configuration under `retrieval.graph_stores.<backend>.<connection>` without exposing connection values. Include an explicitly requested implementation task for `CHANGELOG.md` under `## [Unreleased]`; this draft edits only its own change artifacts.

### 8. Chunk-seeded entry from vector hits

The agent's vector search returns passages; `get_chunk_context` lets it enter the graph at those passages instead of guessing entity names. It is a fifth tool rather than a third `get_facts` selector because its result (facts plus mentioned entities, grouped by chunk) and its `neighbors` argument do not fit `get_facts`, which returns facts only under an exactly-one-selector rule.

Input is at most 10 refs, each exactly `(document_id, chunk_sequence_number)`, the same chunk identity the graph store uses. The tool never trusts that a ref came from a vector hit: each ref is checked against the stored graph like any model-supplied ID, and a ref the graph never stored gets the generic unavailable indication, the same as a hidden one. It is never matched to similar text or a nearby sequence. Validation runs before storage access.

For each visible seed, read the seed and up to `neighbors` (0 to 2) chunks on each side through the stored chunk order of that document only. Bind the walk to the seed's proved revision. Replacement is atomic per document, so one stored chain belongs to one revision; if a neighbour read shows another revision, stop the walk, keep nothing from the other revision and report `source_unavailable`. The walk never crosses into another document or uses section membership. Overlapping windows and repeated seeds are visited once. At most 50 chunks are visited per call, from 10 refs times a 5-chunk window.

For each visited chunk, return accepted facts grounded in it, using the same projection, evidence and recovery path as `get_facts`, and entities with a visible source-scoped mention in it, projected through the caller-visible grouping of decision 5 so the IDs work with `expand_entity` and `find_path`. Items follow seed order, then chunk order; a fact or chunk reached twice is listed once at its first position. A chunk with no accepted fact and no visible mention yields no item, so a lexical-only chunk returns an empty complete result. Facts and entities use the existing 50-item result cap, the call's 1,000-record candidate budget and the 5-second deadline; overflow reports `result_limit`, `candidate_limit` or `deadline` from the existing seven codes. The adapters add one scoped read on each backend: chunks by identity and `NEXT` order within one document and revision, with grounded facts and mention entities, under the same namespace, membership, ACL and accepted-evidence predicates as the other reads.

## Risks / Trade-offs

- **[Same-database limitation]** Writer node settings in the flow and server configuration entries for the same connection name must point to the same database (the same property as vector stores). Without adding any new setting, the bounded initialization read checks that the target namespace has at least one completed document and marks an empty namespace `unavailable` with partial coverage; this catches a wrong or empty database, not a different database that has the same namespace. Two libraries on different databases must configure distinct connection names to guarantee isolated query routing to their own graph.
- **[Pending prerequisites]** Their interfaces may change before merge. Keep contract fixtures and reconcile field names against `add-graph-derivative` before implementation; never copy speculative fields into the resolver.
- **[Membership cost]** Current storage has no bounded ID-only API. Add the narrow adapter operation and fail closed at caps rather than loading an entire table or treating a namespace as a library.
- **[Concurrent updates]** Graph publication is atomic per document, not per multi-hop request. Revalidate sources and support before delivery; omit unverifiable paths and report partial rather than promising a multi-document snapshot.
- **[File backend]** Scoped graph reads are an explicit exception to the agent's protected DuckDB ban. They must never share a raw-SQL execution path or weaken the five existing tools.
- **[Evidence recovery]** Vector identity mappings may be unavailable. The supported fallback is exact stored chunks or an honest incomplete result; ingestion/key migrations need a separate change.
- **[Two-fact depth]** Longer connections and high-degree nodes can be missed. Disclose depth and incomplete reasons; evaluate coverage before adding knobs or indexes.

## Migration Plan

Implement only after prerequisite acceptance. Add port/adapters and access fixtures before the tool functions, then wire conditional schemas/evidence into existing tool mode. Graphs must satisfy the repaired graph-store contract; old unscoped aliases and binary edges are not automatically upgraded. No data migration or destructive action is part of this change. Rollback removes the five tool schemas/dispatch entries and leaves the prior agent and stored graph intact.

## Open Questions

- Upstream vector results do not yet promise to return `chunk_sequence_number`; the index row probably carries it, but `column_mapping` does not name it. Until they do, the agent can seed `get_chunk_context` only from hits that carry both keys. Every ref is still checked against the graph, so this limits use, not safety.
- The retrieval proposals do not fully define `AgentQueryRequest`, `ResultMetadata` or the evidence ledger's concrete internal DTO fields. Their implementation must map to the public graph evidence and coverage fields fixed here; request/poll envelopes and existing SQL/vector source enums remain fixed.
- No live Neo4j server, model or reference workload was used for this draft. Are the initial five-second and scan/fan-out caps sufficient for the target corpora? Tune internal bounds only after the matched evaluation, preserving incomplete semantics.
