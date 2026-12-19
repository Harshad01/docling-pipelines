## ADDED Requirements

### Requirement: Producing-project association
A document set SHALL belong to each existing project referenced by a live producing flow recorded in `data_card.flows[].details.id`, resolved through that flow's `container_id`. Flows without recorded runs SHALL NOT establish association. Missing/deleted flow IDs and inline name-only provenance SHALL NOT invent a project. No user-editable project field SHALL be added to the set or its data card.

#### Scenario: One producing project
- **WHEN** a recorded producing flow belongs to project P
- **THEN** the set is associated with P without a second persisted project assignment

#### Scenario: Multiple producing projects
- **WHEN** recorded producing flows belong to projects P and Q
- **THEN** the set is associated with both P and Q and appears once in each project's filtered results

#### Scenario: Unassigned or deleted producer
- **WHEN** a set has no recorded run, only name-based inline provenance, or only deleted producing flows
- **THEN** it has no derived project, remains accessible by existing unfiltered APIs, and is excluded from project-scoped lists

#### Scenario: Producer changes project
- **WHEN** a recorded producing flow's `container_id` changes
- **THEN** subsequent association queries use the live assignment without rewriting stored data-card history

### Requirement: Project-filtered document set list
GET `/api/v1/document-sets` SHALL accept optional UUID `project_id`, filter by producing-project association before pagination, and retain the existing `items`, `total`, `limit`, and `offset` envelope. `total` SHALL retain its existing page-count meaning. No filter SHALL preserve global listing behavior. Malformed project IDs SHALL return 400; unknown projects SHALL return 404.

#### Scenario: Eligible set listing
- **WHEN** a caller requests project P with limit 5 and offset 5
- **THEN** the API returns at most five distinct P-associated sets after the first five matching sets, with `total` equal to returned page size

#### Scenario: Empty project
- **WHEN** a valid project has no produced sets
- **THEN** the response has empty `items` and `total: 0`

#### Scenario: Invalid project filter
- **WHEN** `project_id` is malformed or names a missing project
- **THEN** the response is respectively 400 or 404 without returning global rows

### Requirement: Containing-library lookup
GET `/api/v1/document-sets/{document_set_id}/document-libraries` SHALL return an array of existing library response DTOs containing the set. It SHALL accept optional `project_id`, `limit`, and `offset` using library-list bounds, filtering before pagination. Missing sets/projects SHALL return 404 and malformed IDs SHALL return 400. The route SHALL NOT modify membership or return library credentials.

#### Scenario: Containing libraries in project
- **WHEN** a set belongs to libraries in projects P and Q and the caller filters by P
- **THEN** only containing libraries assigned to P are returned

#### Scenario: No containing library
- **WHEN** an existing set has no matching memberships
- **THEN** the response is 200 with an empty array

#### Scenario: Lookup validation
- **WHEN** the set/project ID is malformed, unknown, or pagination is out of bounds
- **THEN** the response is 400 for malformed IDs or invalid pagination and 404 for unknown resources
