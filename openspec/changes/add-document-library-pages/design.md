# Design

## Context

See proposal.md for scope and dependencies. The current `DocumentLibrary` domain model and DTOs have no project field; libraries use the unified asset repository. Flows already carry `container_id`, and project services use it for project association. Document sets have no project field. The project page and central route configuration currently support flows but no document asset pages. The BFF's shared proxy (`frontend/server/utils/proxy.ts` and `frontend/server/constants/http-headers.ts`) already requires the incoming browser request and forwards `Cookie`, `Authorization`, `X-Requested-With`, and `X-Transaction-ID` on every proxied data request, including custom `Accept` requests, while dropping `X-Forwarded-For` and `X-Forwarded-Proto`. `frontend/src/hooks/useAuth.ts` reads the `auth` Redux slice (`user`, `authEnabled`, `status`, and role permissions), `frontend/src/services/api/client.ts` sends cookies (`withCredentials: true`), attaches `X-Requested-With` on mutations, and handles 401 session-expiry redirects and 403 permission-denied notifications, and `src/docpipe/api/auth/dependencies.py` accepts session cookies (requiring `X-Requested-With` on cookie mutations) or bearer tokens. Preserve both the existing session/auth flow and local single-user mode without adding a new sign-in gate or fabricating credentials.

The dependent changes are specifications, not merged implementation. Use their published DTOs as the integration boundary. Do not transplant the former flow-scoped retrieval screen or create another graph API.

## Goals / Non-Goals

Provide project navigation, honest provenance/output inspection, membership actions, and one-session agent chat. Keep backend changes confined to asset metadata and queries; no operators, run recording, graph persistence, ACL policy, or retrieval orchestration change here. The operator-development contract therefore adds no operator tasks in this change.

## Decisions

### Reuse the asset application services and repository ports

Add library `project_id` to the plain domain dataclass, `to_dict`/`from_dict`, create/response DTOs, mappers, and configured unified asset repository serialization. Use existing `AssetRepository` ports for project, flow, library, and set reads. Compose project association in application services and wire them in factories/dependencies. Routes validate input and return DTOs only. Neither domain nor application imports repository adapters. No new metadata database or project column on document sets is needed.

Resolve set provenance through the typed data card, then resolve recorded flow IDs through the flow port. This reuses existing identity rather than trusting a URL or mutable set metadata. Project association is organization, not a replacement for authenticated retrieval authorization or document ACL checks. Keep membership validation in the shared application service so REST and Python callers agree.

### Preserve upstream wire fields

| UI purpose | API / fields |
|---|---|
| Project library rows | GET `/api/v1/document-libraries?project_id=...&limit=...&offset=...`, existing array response |
| Library details and members | GET library; GET `/document-libraries/{library_id}/document-sets`, existing `document_sets` envelope |
| Membership mutation | PUT/DELETE `/document-libraries/{library_id}/document-sets?document_sets_ids=...`, 204 |
| Eligible sets | GET `/api/v1/document-sets?project_id=...&limit=...&offset=...`, existing `items`, `total`, `limit`, `offset`; `total` remains page count |
| Card | GET `/api/v1/document-sets/{id}/data-card`; `curator{id,type}`, `purpose`, `summary`, `language`, `collection_criteria`, `propagate_source_acls`, `flows[].details.jobs[].runs[]` |
| Provenance | Run `id`, `executed_at`, `duration`, `operators[]`; operator `type`, `node_id`, `name`, optional `sources[{input,name,paths}]` |
| Outputs | GET `/api/v1/document-sets/{id}/derivatives`; flat response with top-level `vector_stores`, sibling `graph_stores` (no wrapper object), `conflicts` (`provider`, `kind`), `acl_state`, `acl_protected` |
| Containing libraries | New GET `/api/v1/document-sets/{id}/document-libraries?project_id=...&limit=...&offset=...`, existing library response array |
| Agent | POST `/v2/retrieval/agent/search` with `query`, `document_library_id`; GET `/v2/retrieval/agent/search/result/{query_id}` |
| Answer | QueryResponse `request_id`, `generated_text`, SQL/vector `results`, `status`, `execution_time`; typed `additional_info.graph_evidence` and `additional_info.graph_coverage` from `add-graph-retrieval-tools` |

Do not flatten the card or rename returned vector fields (`provider`, `connection`, `path`) in transport. Outputs is a display mapping: a stable row label combines kind with returned location; Connection shows the provider or backend and any returned `connection` label. For a null `connection`, it shows the provider or backend alone. Network connection parameters are never displayed. The derivative response has no entity tables. The graph DTO in `add-graph-derivative` has `backend`, `namespace`, `connection`, `extraction`, `resolution`, and `retrievable`; the resolver's identity key is `(backend, connection, namespace)` with null as a distinct value. Outputs displays that identity and availability. `retrievable` is recorded persistent-sink metadata, not live reachability or permission. A false value means not recorded as a persistent retrievable sink, not a network diagnosis. When the resolver returns distinct rows for two stores sharing a backend/namespace with different `connection` values, retain those rows without browser-side deduplication. The set-level route is not scoped to one library, so a set shared by two libraries shows all its graph targets; a returned `ambiguous_library_target` conflict shows only a generic notice built from `provider` and `kind`. The browser neither loads connection settings nor resolves connections: retrieval tools resolve connections from server configuration mappings at query time. No connection value (no URI, host, port, credential, database name, or filesystem storage path) is exposed, and no writer pointer or flow/node IDs exist or are displayed for graphs in Outputs. A query-time unavailable result is represented by an unavailable state and the agent's safe coverage notice; it does not delete an output row or rewrite card retrievability. No private graph-model fields are exposed. Resolve current outputs once on the server; the browser does not repeat latest-run/dedup logic. The provenance display follows the UI-only timing rule below; it does not choose derivative winners or provide a version-history browser.

### Evidence display and provenance selection

Consume the typed `additional_info.graph_evidence` and `additional_info.graph_coverage` additions from `add-graph-retrieval-tools` alongside unchanged SQL/vector `results`. Keep their server-provided types and authorization-filtered values; do not introduce `ResultItem.source="graph"`. Graph citation identity uses returned `document_id`, `chunk_sequence_number`, `source_refs`, and nullable pages. Display only these returned identities and evidence; do not infer page numbers from chunk sequence or offsets, reconstruct hidden sources, or fetch another endpoint.

The no-evidence predicate is that both SQL/vector results and graph evidence are absent or empty. The no-answer state additionally requires absent generated text. Evidence without generated text remains inspectable; generated text with graph-only evidence has normal source disclosure. Partial response status or incomplete graph coverage produces a visible incomplete notice with plain text for each returned `graph_coverage.reasons` code. Absent coverage is not proof of complete graph search. Use a graph-only fixture with empty results and null pages and a mixed vector/graph fixture with incomplete coverage and null pages.

For each returned card flow, collect runs in returned job/run order. Parse valid timestamps as instants, take the greatest valid time, and display every run tied at that instant in that original order with a tied-latest label. Null/malformed times never outrank valid times. When all times are invalid or null, show all available runs in original order labeled time unavailable and make no latest-run claim. This is a display rule over raw card provenance, independent of the resolver's store-selection precedence; Outputs continues to use the resolver response unchanged.

A project-context set link requires a live derived project association. A set whose producers are all deleted, or which predates card recording, shows not found in that project. A context-free `/ui/document-sets/:document_set_id` link is supported: render available provenance without a project breadcrumb, labeling the set unassigned when no producing project can be resolved. Association fetch failures are errors with retry, never evidence of no producer. Context-free containing-library calls omit the project filter; each returned assigned library links with its own context. When the set has producers in two projects, retain the originating project breadcrumb but build every flow/run link with that producer's own live `container_id`; missing producer projects yield unavailable links, not the page's project substituted as context.

### Carbon page composition

```text
PageLayout
  ProjectDetail
    existing project header + FlowsTable
    DocumentLibrariesSection
      section heading + Refresh
      SharedDataTable / DataTableSkeleton / NoDataEmptyState
  DocumentLibrary
    Breadcrumb + page header
    Tabs / TabList / TabPanels
      Overview
        read-only details
        SharedDataTable + pagination + Add / Remove
        Modal (eligible set selection) / DeleteModal (remove confirmation)
      Chat
        ordered transcript + returned-source disclosure
        TextArea + Send + New session
        InlineLoading / InlineNotification
  DocumentSet
    Breadcrumb + page header
    source and producing flow/job/latest run details
    semantic operator list
    SharedDataTable (Outputs)
    read-only descriptive card + ACL text
    containing-library links
```

Reuse existing table, delete-modal, breadcrumb, page layout, notification, `useIntl`, and centralized logger patterns. Use existing Carbon components and dependencies; a new chat SDK is unnecessary for submit/poll. The exception is `react-markdown` with `remark-gfm` for answers: it builds React elements, ignores raw HTML by default and needs no `dangerouslySetInnerHTML`. Answers are generated from document text, so they are untrusted: images are not loaded, because a remote address could carry document text out of the browser. Add `DocumentLibrary.module.scss`, `DocumentSet.module.scss`, and `DocumentLibrariesSection.module.scss` only as needed. All spacing, sizing, colors, focus treatments, and light/dark themes use Carbon tokens; no literal hex colors or px spacing. Dialog focus returns to its opener. Chat uses a polite live region, preserves composer focus after answers, and renders model/evidence text safely.

Routes follow the existing resource-ID convention: `/document-libraries/:library_id` and `/document-sets/:document_set_id` inside the `/ui` basename, with `project_id` as navigation context. Add central route metadata/generators and resource-name breadcrumbs. A project URL parameter never authorizes content. An unassigned library deep link shows an unassigned state rather than inventing a project.

### API actions and Redux interactions

Add typed document-library/document-set API actions and mappers beside existing flow/project actions; reuse `apiClient`, `proxyRequest`, and `handleProxyError`. New document-asset and retrieval-agent BFF controllers reuse the existing request-based proxy header allowlist (`proxyRequest({ req, ... })` calling `buildForwardHeaders`), which forwards `Cookie`, `Authorization`, `X-Requested-With`, and `X-Transaction-ID` when present into a fresh header object on all proxied data routes without mutating shared default headers, forwarding arbitrary headers, or introducing a token-only option. Preserve existing 401 and 403 handling in both the BFF (`handleProxyError` relays 401/403 status and JSON body) and `apiClient` (session-expiry redirect on 401 and permission-denied toast on 403 while rejecting to callers). Agent submit/poll preserves backend success status, including pending GET 202, and membership PUT preserves 204 with no body; unrelated success defaults stay unchanged.

Mark submit/poll as sensitive at the shared `handleProxyError` path and browser `apiClient` error interceptor, and retain that classification in domain-action logging. For chat errors log only method, route template, status and a fixed safe message; never serialize response bodies, raw errors/configuration, bearer tokens, session cookies, or request/answer/evidence text. Safe classification must be known before an interceptor logs, rather than set by an action after rejection. Preserve error status/body delivery to the UI and existing non-chat logging/stream handling. Tests send the same distinctive sensitive error payload through both shared paths and the action, and concurrent-request tests verify cookie/CSRF/transaction forwarding as well as per-request Authorization isolation. Avoid query text in URLs.

| Interaction | Action / effect |
|---|---|
| Enter project / refresh / next page | `fetchProjectLibraries({projectId, limit, offset})`; cache ordered IDs per project |
| Open library | `fetchLibrary`, `fetchLibrarySets`; verify loaded project context |
| Open add dialog / paginate candidates | `fetchProjectSets`; subtract current membership without discarding later pages |
| Confirm Add | `addLibrarySets`; on 204 invalidate membership (with `is_derivative_available`) and containing-library cache |
| Confirm Remove | `removeLibrarySets`; same invalidation; no set deletion |
| Open set / retry failed region | `fetchDocumentSet`, `fetchDataCard`, `fetchSetDerivatives`, `fetchContainingLibraries`; verify supplied project context or render context-free unassigned state; independent errors |
| Select Chat | Start transient session keyed by principal/library; no query until Send |
| Send | `submitAgentQuestion`, retain returned query ID on the pending turn |
| Pending 202 | `pollAgentResult`; sequential one-second polls while Chat remains active |
| 200 answer / terminal error | Complete/fail that turn and stop polling; combine SQL/vector results with typed graph evidence/coverage for source disclosure and partial notices |
| New session / leave Chat / change identity | Abort local requests, invalidate session generation, clear state as specified; server work may finish |

State is normalized by library/set IDs with query-specific pagination and request IDs. Do not reuse `assetsSlice`'s flow/job-run navigation maps for transcripts. Keep chat only in memory; the agent is stateless, so visible earlier messages are not conversational memory. Never invent `history` or `conversation_id`. A future conversation change must explicitly define its capability, routes, principal/library binding, and current-scope revalidation before a conversation list appears. No such dependency is available now.

### Error and unavailable data semantics

An initial set/library 404 is a not-found page. Optional card/derivative/containing-library failures stay in their own regions with retry, leaving successful regions visible. Null means unavailable; failed means error, never empty. Preserve the resolver's fail-closed unknown ACL state. Chat handles 400 validation, 401 sign-in required, 403 access denied, 404 unknown/expired/not-owned result, 500 generic failure, 501 disabled, and 503 busy. Polling stops on terminal errors; manual retry creates a new query only after an explicit user action. Client navigation cancels observation, not server execution.

## Risks / Trade-offs

- [Dependencies can change before merge] -> pin frontend DTO contract fixtures to the dependent changes and reconcile before implementation; no copied service implementation.
- [Document sets can accumulate producers and lose live flows] -> derive only from resolvable producing flows and display historical provenance without pretending a deleted flow is navigable.
- [Project scoping is mistaken for security] -> keep retrieval authorization and source-document ACL enforcement in the retrieval service; forward the caller's session cookie or bearer token and never a service identity.
- [Membership changes during a chat] -> refresh the member listing; each new question resolves current membership in the agent, not a client-side captured list.
- [Late responses leak into another page] -> request identity, principal/library session keys, aborts, and generation checks.
- [Polling continues for a slow model] -> one pending query per session, sequential polling, and local stop on navigation; do not claim server cancellation.

### Project ownership and compatibility

Use nullable `project_id` for legacy libraries; new API callers can assign an existing project at creation, and assignment is immutable through PATCH. Keep global name uniqueness. Project-filtered lists exclude unassigned libraries, while unfiltered APIs preserve them. Set association is the union of live projects resolved from producing flow IDs with recorded runs in the card; a set with producers in two projects is visible once in each. A project library can add only sets associated with its project, validating the full bulk request before saving. Missing producers establish no association. Existing memberships remain removable after provenance changes. Do not add a library creation or editing UI. Project deletion keeps library/set data and does not reassign it.

This is an explicit compatibility choice: requiring every historical library to acquire a project immediately would break existing callers, while copying project IDs onto sets would duplicate mutable flow ownership. Global asset access is not narrowed by this organizational filter.

## Migration Plan

Ship the backend DTO/domain round-trip and project queries first, then BFF/API actions, Redux, and pages. Existing records must remain readable without project assignment; preserve names, memberships, stored document rows, and cards. Rollback hides the new frontend routes and keeps the additive project data readable by older code. Do not silently reassign libraries, delete sets, or change name uniqueness during migration.

## Open Questions

- The proposed agent spec does not enumerate the complete `AgentQueryRequest` or SQL/vector citation metadata schema. Confirm those merged DTO fields before writing the API client; graph evidence and coverage use the typed `add-graph-retrieval-tools` extension, while requests use the known `query` and `document_library_id` baseline.
- Frontend authentication, cookie/CSRF/bearer forwarding, and role state are present in the inspected tree, while the dependent data-card, derivative, and retrieval services are still pending. Verify end-to-end multi-user cookie/CSRF and bearer propagation across the new document-asset and retrieval-agent routes alongside configured local single-user mode when those dependent services land; this change consumes existing auth and proxy forwarding without adding credential/session tasks.

## Draft verification boundary

This is a spec-only change. New page/controller implementation, unit/browser tests, upstream DTO availability, and multi-user runtime chat acceptance across the new routes are not verified here. Authentication acceptance for the new routes requires an authenticated runtime environment with the dependent asset/retrieval services; no new runtime behavior is claimed. All implementation tasks remain unchecked and this change is not ready for archive.
