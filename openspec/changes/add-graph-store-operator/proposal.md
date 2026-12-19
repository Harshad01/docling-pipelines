# Proposal

## Why

Pipelines need a graph sink that stores document structure and verified facts together. It must never mark a failed write as complete, lose previous facts during replacement, or keep stale or privately sourced connections; graph retrieval cannot be evaluated on a store with those integrity defects.

## What Changes

- Add built-in `graph_store`, category `Storage`, with Neo4j and local file backends behind a graph port.
- Process each document as one unit: lexical graph, producer-local IDs mapped through cross-document resolution under a process-local namespace mutex, grounded facts and document-scoped aliases, then completion.
- Cross-document entity resolution runs inside the sink; there is no separate resolve operator. `kg_extract` remains the separate pure compute operator specified by `add-kg-extract-operator`.
- This version supports at most one `kg_extract` node per flow; merging multiple extractors into one graph is future work because their entities and facts need a separate combination design. Use separate flows and named graphs to compare extractors.
- Replace an edited document's complete graph atomically; remove stale mentions, roles, aliases and edges. Failed writes preserve the previous revision and remain retryable.
- Store `allowed_users` and source provenance so future reads can enforce both library membership and source-document ACLs. Do not create placeholder entities or source-free binary path edges.
- Remove source-deleted documents using vectordb's exact failure boundary: revert all job soft-delete marks, raise on cleanup failure and leave the run `FAILED`, without a lifecycle hook. Input-document upsert failures remain row-local. Return the input table unchanged so `document_set` can follow.
- Store one fact per identical statement in a document, with all its evidence and source names, so counts and citations are not duplicated. Keep the node summary to at most one count line.
- Add frontend operator palette entry under category `Storage`, parameter definition schema, and properties panel for backend selection (Neo4j / local file), provider-specific flow-node connection settings, an optional non-secret `connection` label, required namespace, and entity resolution settings including provider-specific embedding config and secret fields. Flow-node connection settings are used by the writer only; readers resolve connections through server configuration for the matching label or use the default when `connection` is omitted or null. Flow validation checks the label pattern. The derivative card records only backend, `connection` (the label or null), and namespace, with no connection values.

## Non-goals

- KG extraction, admission prompts, new fact sources, retrieval tools, chat, graph visualizers / standalone graph explorer pages, and the later data-card/resolver integration.
- A separate resolution operator, a `Graph` category, graph REST routes, new lifecycle hooks, or chunk-level extraction reuse.
- Production multi-writer guarantees, lease fencing, arbitrary namespace delimiters, reversible global consolidation, identifier/date/number contradiction heuristics, predicate synonym inference, and automatic migration of old graphs.
- Cross-library identity linking at ingestion. Each library uses a separate graph namespace.

## Capabilities

### New Capabilities

- `backend/graph-store-operator`: Per-document graph persistence, resolution, replacement, deletion, source-scoped ACL data, pass-through tables and failure metadata.

### Modified Capabilities

- `frontend/properties-panel`: Operator palette registration, parameter definition, properties panel configuration body, backend selection, logical named-store selection, and required-field validation gating for `graph_store`.
- `frontend/read-only-canvas/run-side-panel`: Formats and displays at most one summary count line for `graph_store` node execution.

## Impact

- **Layers:** Full-stack (Python backend and React frontend).
- **Backend:** add `core/operators/storage/graph_store_operator.py`, shared graph-domain models/port, application write/resolution service, Neo4j/file adapters and factory; register only `graph_store`. Reuse upstream embedding ports for the defined quoted-context check.
- **Frontend:** Adds palette registration in `frontend/src/data/operatorPalette.json`, parameter definition in `frontend/public/parameterDefs/graph_store_paramDef.json`, properties panel in `frontend/src/components/PropertiesPanel/CustomPanels/GraphStore/`, registration in `CommonPropertiesPanel.tsx`, single-line summary formatting in `frontend/src/components/ReadOnlyCanvas/RunSidePanel/NodeSummary/`, and localization messages. Uses Carbon Design System components (`TextInput`, `NumberInput`, `Dropdown`) and tokens. No new BFF routes, `/ui` routing, Redux slices, or SCSS modules required.
- **REST:** existing operator metadata and flow validation reflect registration; no new routes. Changes to the data card (`add-document-set-data-card`), derivative resolution (`add-document-library-derivatives`) and retrieval (`add-retrieval-service`) belong to later changes, not this proposal.
- **Dependencies:** local file storage uses existing dependencies; Neo4j is optional. Any optional dependency declaration requires `uv lock` and editable dev installation sync.
- **Validation and docs:** backend unit tests, adapter contract/fault tests, real Neo4j transaction tests, documented sample flows and operator reference updates. Quality acceptance: the flow is evaluated against the project's evaluation set before and after this change and must not reduce quality; intended integrity fixes are listed, and byte-identical output is not required.
