# Proposal

## Why

Document libraries need a home inside projects where users can inspect their document sets and ask questions about them. The existing APIs and proposed data cards, derivatives, and retrieval agent provide the underlying contracts but no project-scoped pages.

## What Changes

- Add persisted library `project_id`, project-filtered library and document-set lists, and same-project membership checks. Derive document-set project membership from its producing flows rather than a user-editable field.
- Add a Document libraries section beside the project's flows, with links to library and document-set pages.
- Add a read-only document-set page showing source, producing flow/job/latest run, operators, Outputs with returned graph `connection` labels when present, descriptive data-card fields, access-control state, and containing libraries.
- Add a library Overview tab with details and document-set add/remove, and a Chat tab using the retrieval agent's asynchronous submit/poll API. Keep one in-memory session; conversation persistence requires a separate change.
- Display returned SQL/vector results alongside typed graph evidence and coverage; define stable provenance ties, unassigned set pages, and each producer link's project context.
- Use Carbon page headers, Tabs, DataTables, Modal, skeletons, and notifications with keyboard and screen-reader support.

## Dependencies

Build on `add-document-set-data-card`, `add-document-library-derivatives`, `add-retrieval-service`, and `add-retrieval-agent`, which are proposed contracts rather than available implementation. Graph output display additionally consumes `add-graph-derivative`, built on `add-docling-structure-preservation`, `add-kg-extract-operator`, and `add-graph-store-operator`; graph-aware answers consume `add-graph-retrieval-tools`. Frontend session authentication, role gating, BFF credential forwarding, and client cookie/CSRF/401/403 handling are present in the repository; this change consumes the existing auth context and BFF header forwarding while preserving existing local single-user behavior without redefining auth contracts. `add-retrieval-sql-hardening` and `add-retrieval-observability-eval` remain optional and add no UI here.

## Capabilities

### New Capabilities

- `frontend/document-library-page`: library Overview, membership management, and agent chat.
- `frontend/document-set-page`: read-only data card, outputs, and membership inspection.
- `frontend/state/document-assets-slice`: normalized library/set state and scoped asynchronous requests.

### Modified Capabilities

- `backend/document-libraries-api`: project ownership/filtering and project-scoped membership constraints.
- `backend/document-sets-api`: producing-project filtering and containing-library lookup.
- `frontend/project-detail-page`: project Document libraries section and document-set entry points.
- `frontend/bff-proxy`: library/set and retrieval-agent forwarding reusing existing credential/context header forwarding, with success-status and sensitive-chat logging exceptions.
- `frontend/api-client`: sensitive-chat exceptions in shared logging interceptors and domain error logging.

## Non-goals

Bubble charts, lineage visualization, version history, comments, tag editing, library editing, document browsing, permission screens, graph browsing, new retrieval engines/tools, persistent conversations, credential/session wiring, login/RBAC implementation, and operator changes. The document-set page is read-only; it does not PATCH data-card fields or ACL flags.

## Impact

Full-stack: extend library DTO/domain serialization and configured asset repositories, document-library/document-set services and REST routes. Add routes under `/ui`, BFF controllers under `frontend/server/`, typed API actions, a Redux document-assets slice, and Carbon SCSS modules. Existing flow/run links and project flows remain intact. No operator transform, PyArrow schema, registry, pipeline setting, dependency, or changelog change is required by this planning-only draft.
