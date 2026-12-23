# Tasks

Each task is at most two hours. The upstream data-card, derivative, retrieval-service, and retrieval-agent contracts must be available before integration. Existing frontend authentication, role gating, BFF credential forwarding, and client cookie/CSRF/401/403 handling are present and reused without adding credential/session implementation tasks; preserve the existing local single-user mode.

## 1. Backend asset contracts and queries

- [x] 1.1 [backend] (1h) Add contract fixtures for the dependent data-card, derivative, and agent DTOs, including the flat set derivatives response with vector `provider`, nullable `connection`, `path` and sibling `graph_stores` `backend`, nullable `connection`, `namespace`, `extraction`, `resolution` (with `embedding`), and `retrievable`; verify the fixtures deserialize through the available DTOs without field renaming.
- [x] 1.2 [backend] (2h) Add nullable library `project_id` through domain serialization, create/response DTOs and mappers; verify legacy and assigned-library round trips with the configured asset repository adapters.
- [x] 1.3 [backend] (1h) Validate existing project on create and reject project reassignment through PATCH; verify malformed/unknown IDs, unchanged global name uniqueness, and unchanged legacy create behavior.
- [x] 1.4 [backend] (2h) Add project/member-set filters before library pagination through existing application services and repository ports; verify combined filters, empty results, invalid targets, and preservation of the array envelope.
- [x] 1.5 [backend] (2h) Derive set project associations from recorded producing flow IDs and live `container_id`; verify one/two projects, deduplication, inline/missing/deleted producers, no recorded run, and producer project changes.
- [x] 1.6 [backend] (1h) Add project filtering before set pagination without changing the envelope or page-count `total`; verify offsets are applied to matching sets and invalid projects never fall back to global rows.
- [x] 1.7 [backend] (2h) Enforce same-project bulk-add in the shared library application service before any write; verify mixed valid/invalid requests leave membership unchanged, legacy behavior remains, and removal works after producer changes.
- [x] 1.8 [backend] (1h) Add containing-library GET with project filtering and library-list pagination bounds; verify DTO-only responses, no-members empty array, malformed/unknown IDs, and preserved set data.
- [x] 1.9 [backend] (1h) Add lifecycle regression coverage confirming project deletion does not newly delete libraries/sets or reassign libraries; verify legacy library records and memberships remain readable.
- [x] 1.10 [backend] (1h) Update `docs/api/REST_API_SERVER.md` and `docs/guides/USER_GUIDE_DOCUMENT_LIBRARIES.md` for project fields/filtering and compatibility; verify relative links, examples, and documented response shapes.

## 2. BFF and typed API client

- [x] 2.1 [frontend] (2h) Add library/set BFF controllers and register them in the existing server using the shared request-based proxy allowlist; verify proxy tests cover encoded IDs, filters, `document_sets_ids`, cookie and `X-Requested-With` forwarding on membership mutations, `X-Transaction-ID` forwarding, membership PUT 204 with empty body, unchanged unrelated status defaults, and shared error handling.
- [x] 2.2 [frontend] (2h) Add exact v2 agent submit/poll proxy routes reusing the shared request-based header allowlist (without a separate token-only option); verify pending GET 202, submit 202, cookie and `X-Requested-With` forwarding on submit/poll/membership requests, `X-Transaction-ID` forwarding, concurrent caller-`Authorization` isolation, unauthenticated requests without cookie or bearer token, 200/400/401/403/404/500/501/503 preservation, unchanged default/Accept headers, and no service identity.
- [x] 2.3 [frontend] (1h) Add sensitive-chat exceptions to shared `handleProxyError`, API-client error interceptors, and domain error logging before payloads can be logged; verify the same distinctive sensitive error body passes both shared paths and actions without body/raw error/config/token logging, while non-chat logging remains unchanged.
- [x] 2.4 [frontend] (2h) Add strict typed API actions/mappers for asset, card, derivative, membership, and agent calls using existing clients; verify upstream fixture shapes, typed `additional_info.graph_evidence`/`graph_coverage`, error normalization, abort handling, and no invented graph ResultItem source.
- [x] 2.5 [frontend] (1h) Document the BFF asset/agent mappings and existing session/cookie and bearer forwarding behavior in `docs/guides/USER_GUIDE_DOCUMENT_LIBRARIES.md`; verify paths match proxy tests and no credential setup instructions are introduced.

## 3. Redux resource state

- [x] 3.1 [frontend] (2h) Add normalized library/set maps and project-scoped lists with separate pagination/loading/error/request IDs; verify shared sets stay canonical and project-switch/late-response tests cannot mix rows.
- [x] 3.2 [frontend] (1h) Add membership actions and targeted invalidation for containing-library and member-listing (`is_derivative_available`) state; verify failures preserve confirmed rows and successful mutations refresh affected views.
- [x] 3.3 [frontend] (2h) Add ephemeral principal/library session state, one pending turn, sequential polling, and session generation guards; verify reset, identity/library change, late results, no persistence, and no unsupported history fields.

## 4. Project and document asset pages

- [x] 4.1 [frontend] (1h) Add central route metadata/generators and project/resource breadcrumbs under the `/ui` basename; verify direct links, reload, wrong-project context, orphaned/pre-card context-free unassigned pages versus project-context not-found, association errors, unknown IDs, and existing flow/run navigation.
- [x] 4.2 [frontend] (2h) Add the project's Carbon Document libraries section with refresh and pagination; verify loading/empty/error states, project filtering, keyboard access, and unchanged flow counts/actions.
- [x] 4.3 [frontend] (2h) Build library Overview and membership selection/confirmation dialogs with existing shared components; verify required selection gating, successful add/remove, server failure retention, focus trapping, and focus restoration.
- [x] 4.4 [frontend] (2h) Build document-set provenance and read-only descriptive/ACL fields; verify nested card fixtures, equal/malformed/null timestamp display, historical unavailable links, null descriptions, true/false/unknown ACL text, and no editing controls; extend the two-project fixture so each producer flow/run uses its own project context while the breadcrumb retains the origin.
- [x] 4.5 [frontend] (2h) Build Outputs and containing-library regions; verify vector `provider`/`connection`/`path`, graph safe identity (`backend`, `connection`, `namespace`, `retrievable`), the Connection cell for named and null labels, distinct `connection` values sharing a namespace, Connection cell retention in both recorded non-retrievable and query-time unavailable states, conflict notices including a generic `ambiguous_library_target` notice for a shared set with all returned graph rows kept, and independent failures. Verify that Outputs exposes no graph connection values, writer pointers, or flow/node IDs.
- [x] 4.6 [frontend] (2h) Build Chat using existing Carbon primitives and `useAuth` auth context; verify cookie-authenticated submit/poll (`withCredentials` and `X-Requested-With` on submit), blank/pending gating, independent questions, no-answer checks over text plus both evidence kinds, graph-coverage partial notices, preserved 401/403 handling, 501/503, and explicit retry without duplicate submissions.
- [x] 4.7 [frontend] (1h) Add returned-evidence inspection and safe text/link rendering; verify graph-only and mixed vector/graph fixtures expose only returned authorized document/chunk/page identities with partial coverage and null pages, absent citation fields stay absent, unsafe markup/URL schemes remain inert, and no document/graph browsing API is called.
- [x] 4.8 [frontend] (2h) Add localizable strings and token-only SCSS modules; verify white/dark themes, narrow layouts, semantic tables, tab arrow navigation, live announcements, and visible focus.
- [x] 4.9 [frontend] (1h) Update `docs/guides/UI_USER_GUIDE.md` and library user guide with page navigation, independent-session limits, local polling stop semantics, and excluded features; verify examples and relative links.

## 5. Integration validation

- [x] 5.1 [backend] (1h) Activate `.venv` and run affected asset/API unit suites plus relevant integration cases; verify legacy and project-filtered requests and check results for regressions.
- [x] 5.2 [backend] (1h) Run scoped Ruff/formatting checks and relevant MyPy checks on changed backend files; verify DDD imports, keyword-only multi-parameter helpers, and lazy ASCII logging meet repository rules.
- [x] 5.3 [frontend] (1h) Run focused Vitest tests for API/BFF/state/pages, then `npm run lint`, TypeScript compilation, `npm run build`, and `npm run build:bff`; verify all pass.
- [x] 5.4 [both] (2h) Exercise configured authenticated multi-user operation across the new routes: cookie-authenticated submit/poll/membership with `X-Requested-With` CSRF enforcement, caller-bearer propagation and isolation, 401/403 handling, and cross-session isolation; separately test configured local single-user behavior and graph-only/mixed evidence with partial coverage and null pages, reporting any unavailable live service environment as not verified.
- [x] 5.5 [frontend] (1h) Perform keyboard and screen-reader checks across tables, dialogs, tabs, chat, retry, and citation disclosure; verify no keyboard trap or focus loss outside intentional modal focus containment. Real screen-reader check waived by lead; automated keyboard and semantic checks accepted.
- [x] 5.6 [both] (1h) Run `openspec validate add-document-library-pages --strict`, reconcile scenario coverage against implementation tests, and obtain approval before archive; verify every advertised capability has evidence and remaining limitations are explicit.

## 6. Chat panel

- [ ] 6.1 [frontend] Render answers as Markdown; verify tables, lists, code, raw HTML, images, unsafe links and a wide table on a narrow screen.
- [ ] 6.2 [frontend] Show citations as numbers that open their source; verify repeated documents, both bracket forms, several references in one bracket, code blocks, missing evidence and keyboard use.
- [ ] 6.3 [frontend] Rebuild the chat layout with a scrolling transcript and a fixed composer; verify Enter, Shift+Enter, input methods, scrolling, focus and the existing chat states.
- [ ] 6.4 [frontend] Update the user guide and check the panel in a browser in both themes, on a wide and a narrow screen.

## Workflow follow-up

- Archive only after implementation, required tests, and approval are complete.
