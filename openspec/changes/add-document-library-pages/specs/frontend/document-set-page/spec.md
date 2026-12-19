## Purpose

Let users inspect a document set's provenance, descriptive data card, derivative outputs, and containing libraries inside its producing project.

## ADDED Requirements

### Requirement: Document set route and provenance
The UI SHALL provide `/ui/document-sets/:document_set_id` with optional project context. A project-context page SHALL verify a live producing-project association before rendering. A context-free page SHALL support existing sets without inventing a project breadcrumb. It SHALL display recorded sources, flow/job/run provenance and operators, with unavailable fields marked absent.

#### Scenario: Recorded provenance
- **WHEN** a set has a recorded producing flow and run
- **THEN** the page shows source input/name/paths, flow id/name, job id, run id/time/duration, and operator type/name in recorded order

#### Scenario: Available flow and run links
- **WHEN** the recorded flow or job run still exists
- **THEN** its link uses the existing flow or run route with that producer flow's live project context, independently of the page breadcrumb

#### Scenario: Missing historical flow
- **WHEN** a recorded producing flow was deleted
- **THEN** its recorded name/id remains visible as unavailable without a broken active link

#### Scenario: Incomplete card
- **WHEN** a card has no sources, runs, or operator details
- **THEN** the missing region says unavailable without inferring values from current flow configuration

#### Scenario: Orphaned or historical set with project context
- **WHEN** the set has no remaining live producer or predates run-card recording and its URL includes a project
- **THEN** association fails and the page shows not found in this project without inferring its previous project

#### Scenario: Orphaned or historical set without project context
- **WHEN** an existing orphaned or pre-card set is opened without project context
- **THEN** an unassigned detail page shows available card data, marks missing provenance unavailable, and has no invented project breadcrumb

#### Scenario: Association request fails
- **WHEN** resolving producing-project association fails rather than returning no association
- **THEN** the page shows the appropriate error with retry, not an unassigned page or empty provenance

#### Scenario: Producers in two projects
- **WHEN** a set opened from project P has live producer flows in P and Q
- **THEN** its breadcrumb remains P, the P producer links with P context, and the Q producer links with Q context

### Requirement: Stable provenance timing display
For each flow, the UI SHALL show all runs tied at the greatest valid `executed_at`, in returned job/run order, labeling a tie without selecting a winner. Null or malformed timestamps SHALL NOT outrank valid timestamps. If no valid time exists, all runs SHALL appear in returned order labeled time unavailable, without claiming a latest run. This display rule SHALL NOT alter derivative resolver precedence.

#### Scenario: Equal latest timestamps
- **WHEN** two jobs contain runs with the same greatest valid timestamp
- **THEN** both runs and their operators appear in returned job/run order with a tied-latest label

#### Scenario: Mixed valid malformed and null timestamps
- **WHEN** runs have a valid latest timestamp plus malformed and null times
- **THEN** only the valid latest run supplies the latest provenance display; invalid times do not replace it

#### Scenario: No valid timestamps
- **WHEN** all run timestamps are malformed or null
- **THEN** their provenance remains visible in returned order labeled time unavailable, without a latest-run claim

### Requirement: Outputs table
Outputs SHALL show Derivative name, Connection, and Path columns, with kind and availability visible. Rows SHALL preserve resolver selection and deduplication across the top-level `vector_stores` and `graph_stores` lists of the flat set derivatives response. Connection SHALL show the provider or backend plus any non-null `connection` label. The browser SHALL NOT fetch or infer hosts, credentials, or hidden database paths to fill cells.

#### Scenario: Vector output
- **WHEN** the resolver returns a vector item with `provider`, a `connection` label or null, and `path`
- **THEN** its row identifies the vector derivative, shows provider and any returned `connection` label as Connection (provider alone when null), and `path` as Path

#### Scenario: Graph output shows its connection label
- **WHEN** top-level `graph_stores` returns `backend`, a `connection` label or null, `namespace`, and `retrievable`
- **THEN** the row identifies the graph derivative, shows the backend and any returned `connection` label as Connection (backend alone when null), and shows the namespace as Path, without connection values, writer pointers, or flow/node IDs for graphs

#### Scenario: Missing or conflicting output
- **WHEN** output location details are null or resolver conflicts are returned
- **THEN** missing cells say unavailable and a conflict notice appears without choosing a different store locally

#### Scenario: Shared set with several graph targets
- **WHEN** the set belongs to two libraries, the set derivatives response returns two graph targets, and `conflicts` may include kind `ambiguous_library_target`
- **THEN** the page shows every returned graph row, and any conflict shows a generic notice built only from the returned `provider` and `kind`, without naming another library, namespace, or connection and without hiding or choosing rows locally

#### Scenario: No derivatives
- **WHEN** resolution succeeds with empty store lists
- **THEN** Outputs shows an empty state without querying physical stores

### Requirement: Graph persistence and live availability
Graph `retrievable` SHALL be displayed as recorded persistent-sink metadata, not current reachability or permission. The browser SHALL NOT probe stores or resolve connections. It SHALL retain recorded graph output rows when a query reports the store unavailable, displaying an unavailable state and the returned safe incomplete-coverage notice without changing recorded metadata.

#### Scenario: Distinct graph stores share a namespace
- **WHEN** two returned graph derivatives share backend and namespace but have different `connection` values, including a null value next to a named label
- **THEN** the page keeps the resolver's distinct rows and shows each row's returned connection label when present, without merging rows or requesting connection data

#### Scenario: Persistent graph currently unreachable
- **WHEN** a graph output has `retrievable: true` but agent coverage reports it unavailable
- **THEN** the output retains its Connection cell and remains labeled recorded persistent while the query shows an unavailable state and incomplete availability, without claiming the store is reachable

#### Scenario: Non-retrievable returned graph output
- **WHEN** a graph output has `retrievable: false`
- **THEN** the page keeps the returned Connection cell and displays an unavailable state as not recorded as a persistent retrievable sink without guessing network status or access rights

### Requirement: Read-only data card and access state
The page SHALL display curator `id`/`type`, purpose, summary, language, collection criteria, and the three-state `propagate_source_acls`. True SHALL read Source ACLs propagated, false Source ACLs not propagated, and null Unknown. Unknown SHALL NOT be presented as public access. Descriptive fields and the ACL flag SHALL have no editing controls.

#### Scenario: Missing descriptive values
- **WHEN** descriptive fields are null
- **THEN** they display Not provided rather than generated values

#### Scenario: Unknown ACL
- **WHEN** `propagate_source_acls` is null
- **THEN** the page displays Unknown and explains retrieval may be restricted

### Requirement: Containing libraries and page feedback
The page SHALL list containing libraries filtered to the current project, or all returned memberships without project context. Links SHALL use each library's assigned project. Loading, no memberships, absent card, and failed regions SHALL be distinct. Semantic headings/tables and keyboard-operable named links SHALL use Carbon tokens. Missing resources SHALL show not found; other errors SHALL offer retry.

#### Scenario: Membership list
- **WHEN** two project libraries contain the set
- **THEN** both names link to their library pages without listing libraries outside the project

#### Scenario: Partial page failure
- **WHEN** provenance loads but Outputs fails
- **THEN** provenance remains visible and Outputs shows an error with retry instead of no outputs

#### Scenario: Keyboard inspection
- **WHEN** a keyboard or screen-reader user navigates the page
- **THEN** headings, table column labels, source links, and retry controls are reachable and named without relying on color

#### Scenario: Authentication or access failure
- **WHEN** a page request returns 401 or 403
- **THEN** the affected region shows sign-in required or access denied rather than an empty or generic not-found state
