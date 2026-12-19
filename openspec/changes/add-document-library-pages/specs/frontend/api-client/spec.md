## MODIFIED Requirements

### Requirement: Structured request and response logging interceptors
The API client layer SHALL intercept all outgoing requests, successful responses, and network/server errors to emit structured log messages using the project logger utility (`logUtil`). For retrieval-agent chat errors, interceptors SHALL log only method, route template, status and a fixed safe message, excluding response payloads, query/answer/evidence text, Authorization, and raw error/config objects.

#### Scenario: Outgoing request logged at debug level
- **WHEN** any HTTP request is dispatched through `apiClient`
- **THEN** the request interceptor logs the HTTP method, request URL, and base URL at debug level

#### Scenario: Successful response logged at debug level
- **WHEN** an HTTP response is received
- **THEN** the response interceptor logs the HTTP method, URL, status code, and status text at debug level

#### Scenario: HTTP response error logged with status and payload
- **WHEN** the server returns an HTTP 4xx or 5xx error response for a non-chat request
- **THEN** the error interceptor logs the error with HTTP status, URL, and response data payload

#### Scenario: Network failure without response logged
- **WHEN** a request fails due to network disconnection or timeout without receiving a server response
- **THEN** the error interceptor logs a "No response received from server" error with the request method and URL

#### Scenario: Sensitive chat error passes through the shared interceptor
- **WHEN** the shared API client receives a retrieval-agent error body containing query text, answer text, source evidence or a token
- **THEN** the error remains available to the caller but interceptor logs contain only safe metadata and none of those values or raw error/config objects


### Requirement: Error handling and propagation conventions
Domain API actions SHALL log operational errors with contextual details and re-throw caught exceptions by default for Redux thunks, with specific mount actions permitted to absorb errors to prevent unhandled rejection loops. Retrieval-agent chat actions SHALL log only fixed safe messages and request status metadata, never error payloads, raw error/config objects or Authorization; they SHALL retain the existing re-throw behavior.

#### Scenario: Standard action logs error and re-throws
- **WHEN** a standard API action (e.g. `createFlow`, `getProviderModels`) fails
- **THEN** the action logs the error via `logUtil.error` and re-throws the error for caller handling

#### Scenario: Self-dispatching action absorbs error on failure
- **WHEN** `getOperatorMetadata` fails during canvas initialization
- **THEN** the action logs the error via `logUtil.error` and absorbs it without throwing, preventing global unhandled rejection cascades

#### Scenario: Chat action does not log the propagated payload
- **WHEN** a chat error has passed through the shared interceptor to its domain action
- **THEN** the action re-throws for UI handling without logging its sensitive body, raw exception or request configuration

