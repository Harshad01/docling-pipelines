## Purpose

Give each document library a project-scoped home for inspecting its document sets and asking questions through the retrieval agent.

## ADDED Requirements

### Requirement: Library route and tabs
The UI SHALL provide `/ui/document-libraries/:library_id?project_id=:project_id` with Overview and Chat tabs and project breadcrumbs. It SHALL verify project context against the loaded library before displaying content. Overview SHALL show name, description, purpose, creation and update times, and the document sets table. Library metadata SHALL be read-only.

#### Scenario: Deep link
- **WHEN** a user opens a valid library URL directly
- **THEN** the page loads the library, resolves its project breadcrumb, and selects Overview

#### Scenario: Wrong project context
- **WHEN** the URL project differs from the library's project
- **THEN** the page shows a not-found state without rendering that library's details

### Requirement: Document set membership controls
Overview SHALL offer Add document sets and Remove actions using existing membership endpoints. The add dialog SHALL list eligible sets from the library's project, exclude existing members, and enable Add only with a selection. Remove SHALL require confirmation and remove only membership. Both actions SHALL wait for server success before refreshing membership and derivative state.

#### Scenario: Add selected sets
- **WHEN** the user selects eligible sets and confirms Add
- **THEN** one bulk PUT uses `document_sets_ids`, the dialog closes after 204, and the updated table appears

#### Scenario: No selection
- **WHEN** the add dialog has no selected sets
- **THEN** Add is disabled

#### Scenario: Remove membership
- **WHEN** the user confirms removal of a member
- **THEN** the bulk DELETE uses `document_sets_ids`, the member disappears after 204, and the document set remains stored

#### Scenario: Mutation fails
- **WHEN** add or remove returns an error
- **THEN** confirmed membership remains unchanged and an actionable error is shown without closing the dialog

### Requirement: Single-session agent submission
Chat SHALL keep one session in memory for the current library and signed-in user. Each nonblank question SHALL submit `query` and `document_library_id` using the agent contract, then poll its returned `query_id`. Send SHALL be disabled for blank text and while a turn is pending. The UI SHALL NOT invent history or conversation request fields absent from that contract.

#### Scenario: Submit and poll
- **WHEN** the user submits a question and POST returns 202
- **THEN** the question and pending indicator appear and the UI polls until a terminal result or error

#### Scenario: Stateless follow-up
- **WHEN** the user submits a second question without a conversation extension
- **THEN** earlier turns remain visible but the request carries only supported agent fields, and the UI explains questions are independent

#### Scenario: Reset session
- **WHEN** the user starts a new session, reloads, changes library, or signs out
- **THEN** prior turns and pending UI state are cleared without browser persistence

### Requirement: Answer and citation display
Chat SHALL display `generated_text`, SQL/vector `results`, and typed `additional_info.graph_evidence` with `additional_info.graph_coverage` when returned. Citation inspection SHALL use only returned authorized document/chunk/page identities; missing pages SHALL remain unavailable. Partial status or incomplete graph coverage SHALL show an incomplete-results notice. The UI SHALL NOT invent `ResultItem.source="graph"` or fetch a document/graph browser.

#### Scenario: Partial result
- **WHEN** polling returns 200 with `status: "partial"`
- **THEN** the answer and returned sources appear with an incomplete-results notice

#### Scenario: Empty answer
- **WHEN** a successful response has no generated text, empty/null SQL/vector `results`, and empty/null `additional_info.graph_evidence`
- **THEN** Chat shows a no-answer state rather than fabricating an answer, retaining any returned incomplete-coverage notice

#### Scenario: Safe evidence rendering
- **WHEN** returned evidence contains markup or a source URL with an unsafe scheme
- **THEN** it is rendered as inert text and no unsafe link can execute

#### Scenario: Graph-only answer with no SQL or vector hits
- **WHEN** a response has generated text, empty `results`, authorized `additional_info.graph_evidence`, and null page metadata
- **THEN** Chat displays the answer and inspectable graph sources with returned document IDs and chunk sequence numbers, leaves pages unavailable, and does not show a no-evidence state

#### Scenario: Mixed evidence with partial graph coverage
- **WHEN** a response contains SQL/vector `results`, graph evidence, and incomplete `graph_coverage` with `reasons` codes
- **THEN** Chat exposes both evidence kinds and the incomplete notice with plain text for each returned reason code, without relabeling a result as source graph

#### Scenario: Evidence without generated text
- **WHEN** generated text is absent but either SQL/vector results or graph evidence is nonempty
- **THEN** the UI shows the returned evidence and states that answer text is unavailable rather than claiming no evidence

### Requirement: Formatted answer text
Chat SHALL render `generated_text` as Markdown with paragraphs, headings, lists, emphasis, code and tables. Raw HTML in an answer SHALL be shown as text, except that `<br>` is a line break. Images SHALL NOT be loaded. Only `http` and `https` links SHALL be active. A wide table SHALL scroll inside the answer, never the page. The question SHALL be shown as plain text.

#### Scenario: Answer with a table
- **WHEN** an answer contains a Markdown table with 20 rows and a long text column
- **THEN** a table with header cells is shown, its text wraps, and the page has no horizontal scrollbar at 375 pixels width

#### Scenario: Line break in a table cell
- **WHEN** a table cell contains `Total<br>Tax`
- **THEN** the cell shows two lines and no `<br>` text

#### Scenario: Unsafe content in an answer
- **WHEN** an answer contains a script tag, an image with a remote address and a link with a `javascript:` address
- **THEN** no script runs, no request leaves the browser and the link is plain text

### Requirement: Readable citations
Chat SHALL show each `[doc:<id>]` and `[chunk:<id>:<n>]` citation as a small number instead of the ID, also when it is written with `【】`. The same document SHALL keep its number within an answer. The accessible name SHALL state the document name when returned, otherwise the ID. Activating a number SHALL open the sources and move focus to that document. A cited document without returned evidence SHALL have a number that is not a control.

#### Scenario: Two citations of one document
- **WHEN** an answer cites document A, then B, then A again
- **THEN** the numbers 1, 2 and 1 are shown and no document ID is visible in the answer text

#### Scenario: Open a cited source
- **WHEN** a keyboard user activates number 2
- **THEN** the sources open and focus moves to the evidence of document B

#### Scenario: Sources opened again
- **WHEN** the user activates a number, closes the sources and opens them with their own button
- **THEN** focus stays on that button

#### Scenario: Citation inside code
- **WHEN** the text `[doc:x]` is inside a code block
- **THEN** it stays unchanged

### Requirement: Chat layout
The transcript SHALL scroll between a fixed header and a composer that stays visible. A question and its answer SHALL be distinguishable without relying on color alone. Enter SHALL send and Shift+Enter SHALL add a line, but Enter SHALL NOT send while an input method is composing text. A new question SHALL be scrolled into view. When an answer arrives, the transcript SHALL scroll only if the reader was at its end.

#### Scenario: Long answer
- **WHEN** an answer is longer than the window
- **THEN** the composer stays visible and only the transcript scrolls

#### Scenario: Reader scrolled up
- **WHEN** the reader looks at an earlier answer while a new answer arrives
- **THEN** the scroll position does not change

### Requirement: Pending work and errors
Leaving Chat or changing identity/library SHALL stop local polling and prevent late responses from appearing elsewhere. The UI SHALL explain that stopping local polling does not cancel server work. It SHALL show normalized errors for 400/401/403/404/500, disabled service for 501, and busy service for 503. A retry SHALL require an explicit action and never duplicate a pending submission automatically.

#### Scenario: Delayed poll after navigation
- **WHEN** a response arrives after the user leaves the library
- **THEN** it does not populate the newly opened page or session

#### Scenario: Disabled or busy agent
- **WHEN** submission returns 501 or 503
- **THEN** the pending state clears and the user sees respectively an unavailable or busy message

#### Scenario: Result expired
- **WHEN** polling returns 404
- **THEN** polling stops, the user sees that the result is unavailable, and can explicitly submit again

### Requirement: Library page states and accessibility
The page SHALL use Carbon tabs, tables, dialogs, loading indicators, and notifications. Tab changes SHALL support arrow keys; dialogs SHALL trap focus and restore it to the trigger; pending status and answers SHALL be announced politely without moving focus. Loading, no members, no eligible sets, and failed fetches SHALL have distinct states with retry on failure.

#### Scenario: Empty library
- **WHEN** membership finishes loading with zero sets
- **THEN** Overview shows an add-sets empty state and Chat explains there are no document sets to query

#### Scenario: Keyboard membership editing
- **WHEN** a keyboard user opens and closes the add dialog
- **THEN** every selection and action is reachable, the dialog has an accessible name, and focus returns to Add document sets

#### Scenario: Load error
- **WHEN** loading the library or membership fails
- **THEN** the failed region shows an error and retry, never a misleading empty state

### Requirement: App-provided authentication context
The page SHALL use the app's provided auth context and preserve existing local single-user use without adding credential/session wiring or RBAC. It SHALL show clear sign-in-required and access-denied states for 401 and 403. A principal/context change SHALL clear prior chat content. Authentication and RBAC for multi-user operation SHALL remain upstream prerequisites; these scenarios specify required behavior, not verified authentication functionality.

#### Scenario: Unauthorized or forbidden response
- **WHEN** a page or chat call returns 401 or 403
- **THEN** the affected region shows respectively sign-in required or access denied, without retrying under another identity

#### Scenario: Local single-user operation
- **WHEN** the application is running in its existing local single-user mode
- **THEN** the pages use that context without introducing a new sign-in prerequisite or token configuration
