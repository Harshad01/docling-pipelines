## ADDED Requirements

### Requirement: Document asset forwarding
The BFF SHALL forward library list/detail, membership GET/PUT/DELETE, set list/detail, data-card GET, derivatives GET, and containing-library GET from `/api` to `/api/v1`. It SHALL preserve `project_id`, pagination, and the existing `document_sets_ids` query spelling. It SHALL use shared proxy/error helpers and encode every path and query value.

#### Scenario: Library membership mutation
- **WHEN** the UI sends PUT `/api/document-libraries/L/document-sets?document_sets_ids=A,B`
- **THEN** the BFF forwards to `/api/v1/document-libraries/L/document-sets` with the same query value and preserves the 204 response

#### Scenario: Cookie-authenticated membership mutation
- **WHEN** a signed-in cookie user sends PUT or DELETE `/api/document-libraries/L/document-sets?document_sets_ids=A,B` with `Cookie` and `X-Requested-With` headers and no `Authorization` header
- **THEN** the BFF forwards `Cookie`, `X-Requested-With`, and `X-Transaction-ID` when present to `/api/v1/document-libraries/L/document-sets` and preserves the 204 response with an empty body

#### Scenario: Project filtering
- **WHEN** a library or set list request includes `project_id`, `limit`, and `offset`
- **THEN** all three parameters reach the backend without query injection or removal

### Requirement: Agent submit and poll forwarding
The BFF SHALL map POST `/api/retrieval/agent/search` to `/v2/retrieval/agent/search` and GET `/api/retrieval/agent/search/result/:query_id` to `/v2/retrieval/agent/search/result/:query_id`. It SHALL reuse the shared credential and context header forwarding, preserve DTO bodies and HTTP status, and neither substitute a service identity nor add `/api/v1` to agent paths. Requests without credentials SHALL retain the backend's configured local or authenticated behavior.

#### Scenario: Accepted request
- **WHEN** the browser submits a question with a bearer token
- **THEN** the backend receives the same bearer token and request DTO, and its 202 body with `query_id` reaches the browser unchanged

#### Scenario: Cookie-authenticated agent submit
- **WHEN** a signed-in cookie user submits POST `/api/retrieval/agent/search` with `Cookie` and `X-Requested-With` headers and no `Authorization` header
- **THEN** the BFF forwards both headers and the request DTO to `/v2/retrieval/agent/search`, and the backend's 202 body with `query_id` reaches the browser unchanged

#### Scenario: Cookie-authenticated agent poll
- **WHEN** a signed-in cookie user polls GET `/api/retrieval/agent/search/result/:query_id` with a `Cookie` header and no `Authorization` header
- **THEN** the BFF forwards the `Cookie` header to `/v2/retrieval/agent/search/result/:query_id` and relays pending 202 or terminal responses unchanged

#### Scenario: Pending poll
- **WHEN** the backend returns 202 for a result poll
- **THEN** the BFF returns 202 without treating it as a final answer

#### Scenario: Missing authentication
- **WHEN** the browser provides neither a session `Cookie` nor a bearer `Authorization` header and the backend requires authentication
- **THEN** the BFF provides no substitute credentials and the backend's 401 reaches the UI

### Requirement: Document asset error normalization
New API actions SHALL preserve backend `ErrorResponse` codes and safe messages through the shared error path. Connection failures SHALL become a generic retriable failure. Logs SHALL NOT contain session cookies, authorization tokens, query text, answers, or evidence. The BFF SHALL NOT convert failed requests into successful empty responses.

#### Scenario: Agent error response
- **WHEN** the backend returns 401, 403, 501, 503, or an owner-scoped 404
- **THEN** the UI receives the status and safe normalized error needed for its authentication, access-denied, unavailable, busy, or result-unavailable state

#### Scenario: Backend disconnected
- **WHEN** the backend connection fails
- **THEN** the caller receives a generic error with no credentials or raw network details

#### Scenario: Existing local use
- **WHEN** the app and backend are configured for existing local single-user operation
- **THEN** forwarding preserves that mode without requiring a new token, login flow, or service identity

## MODIFIED Requirements

### Requirement: Credential and context header forwarding
Every proxied data request SHALL forward the `Cookie`, `Authorization`, `X-Requested-With` and `X-Transaction-ID` headers from the browser request to the REST API when present, including requests that set their own `Accept` header, without mutating shared default headers or substituting a service identity. New document-asset and retrieval-agent routes SHALL reuse this request-based header allowlist. The BFF SHALL NOT forward `X-Forwarded-For` or `X-Forwarded-Proto`.

#### Scenario: Cookie reaches backend
- **WHEN** the browser calls `GET /api/flows` with a session cookie
- **THEN** the REST API receives the same `Cookie` header

#### Scenario: CSRF header reaches backend
- **WHEN** the browser sends `X-Requested-With` on a mutation
- **THEN** the REST API receives it

#### Scenario: Cookie reaches backend on a custom Accept request
- **WHEN** the browser downloads a job run report, which sends `Accept: text/csv`
- **THEN** the REST API receives the `Cookie` header as well

#### Scenario: Client forwarding headers are dropped
- **WHEN** the browser sends `X-Forwarded-For` to the BFF
- **THEN** the REST API call does not carry that header

#### Scenario: Cookie, CSRF, and transaction headers reach backend on new routes
- **WHEN** the browser calls a document-asset or retrieval-agent route with `Cookie`, `X-Requested-With`, and `X-Transaction-ID` and no `Authorization` header
- **THEN** the REST API receives all three forwarded headers while `X-Forwarded-For` and `X-Forwarded-Proto` remain excluded

#### Scenario: Caller Authorization is isolated per request
- **WHEN** two concurrent document-asset or retrieval-agent requests supply different `Authorization` bearer headers and a third request supplies none
- **THEN** each backend request contains only its own caller's `Authorization` when supplied, the third contains none, and shared default headers remain unchanged


### Requirement: Successful responses are relayed unchanged
The BFF SHALL relay the backend payload of a successful call. Create and cancel routes SHALL reply with the backend status. Delete routes SHALL reply with the backend status and an empty body. Retrieval-agent submit/poll routes SHALL preserve backend success statuses, including pending GET 202. Document-library membership PUT SHALL preserve backend 204 with an empty body. Other routes SHALL reply with HTTP 200 and the backend payload.

#### Scenario: Create route
- **WHEN** the backend answers `201` with `{ "id": "new" }` to a flow creation
- **THEN** the BFF replies `201` with `{ "id": "new" }`

#### Scenario: Delete route
- **WHEN** the backend answers `204` to a flow deletion
- **THEN** the BFF replies `204` with an empty body

#### Scenario: Pending agent GET remains pending
- **WHEN** GET of an agent result returns backend 202 with a pending payload
- **THEN** the BFF replies 202 with that unchanged payload, not 200

#### Scenario: Membership PUT preserves no content
- **WHEN** the backend returns 204 for document-library membership PUT
- **THEN** the BFF replies 204 with an empty body


### Requirement: Backend errors are relayed with their status and body
The BFF SHALL relay error status and body when the backend fails. For non-chat requests, status, body, and fallback message SHALL be written to the server log. Chat errors SHALL log only method, route template, status, and a fixed safe message, omitting body, raw error/config, Authorization, and Cookie headers. For streamed error bodies, the BFF SHALL parse at most 64 KB as JSON or reply with a fallback error object, and SHALL NOT pass a stream to `res.json()`.

#### Scenario: Backend returns 404 with detail
- **WHEN** the backend answers `404` with `{ "detail": "Project not found" }`
- **THEN** the BFF replies `404` with `{ "detail": "Project not found" }` and logs the status and body

#### Scenario: Streamed error body that is JSON
- **WHEN** a report download fails with `404` and a streamed body `{"detail":"Job run not found"}`
- **THEN** the BFF replies `404` with `{ "detail": "Job run not found" }` and does not throw

#### Scenario: Streamed error body that is not JSON
- **WHEN** a report download fails with `502` and the streamed body is `Bad gateway`
- **THEN** the BFF replies `502` with `{ "error": "Failed to download job run report" }`

#### Scenario: Streamed error body above the size cap
- **WHEN** a streamed error body exceeds 64 KB
- **THEN** the BFF stops reading, destroys the stream, and replies with `{ "error": <fallback message> }`

#### Scenario: Sensitive chat error passes through the shared handler
- **WHEN** a retrieval-agent error body contains query text, answer text, source evidence or a token
- **THEN** the shared BFF error handler relays the backend status/body for UI handling but its logs contain none of those values, raw error objects or request configuration

