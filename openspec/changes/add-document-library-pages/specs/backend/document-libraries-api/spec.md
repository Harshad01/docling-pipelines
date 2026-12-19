## ADDED Requirements

### Requirement: Library project assignment
Library create requests and responses SHALL accept and return nullable UUID `project_id`, persisted with the library. A supplied project SHALL exist. Missing values on existing records or legacy create requests SHALL load as null. Project assignment SHALL be immutable through library PATCH. Existing name uniqueness and library/set identifiers SHALL remain unchanged.

#### Scenario: Create within a project
- **WHEN** a caller creates a library with a valid existing `project_id`
- **THEN** create and subsequent reads return that ID, including after repository reload

#### Scenario: Legacy compatibility
- **WHEN** an old record or create request has no `project_id`
- **THEN** the library remains readable with null project assignment and its memberships are preserved

#### Scenario: Invalid project
- **WHEN** creation supplies a malformed UUID or an unknown project
- **THEN** it returns respectively 400 or 404 and no library is created

#### Scenario: Reassignment rejected
- **WHEN** PATCH includes `project_id`
- **THEN** the request returns 400 and assignment and membership remain unchanged

### Requirement: Project-filtered library listing
GET `/api/v1/document-libraries` SHALL accept optional `project_id` and `document_set_id` filters, combined with AND and applied before limit/offset. The existing array response SHALL be preserved. Without filters, existing global listing behavior SHALL remain available. Malformed filter UUIDs SHALL return 400 and unknown project/set filters SHALL return 404.

#### Scenario: Project library page
- **WHEN** a project has libraries and another project also has libraries
- **THEN** filtering by the first project returns only its libraries and excludes null assignments

#### Scenario: Combined filters and pagination
- **WHEN** a request filters by project and member set with limit/offset
- **THEN** pagination applies to libraries matching both filters, not to an already paginated global list

#### Scenario: No matching libraries
- **WHEN** valid filters match no libraries
- **THEN** the response is 200 with an empty array

#### Scenario: Invalid or absent filter target
- **WHEN** a filter is malformed or names an unknown project/set
- **THEN** the request returns respectively 400 or 404 without an unfiltered fallback

### Requirement: Project-scoped membership eligibility
For a project-assigned library, bulk-add SHALL validate that every requested set has that project among its producing projects before changing membership. A cross-project or unassigned set SHALL return 400 with no partial additions. Existing duplicate/unknown-set checks and `document_sets_ids` spelling SHALL remain intact. Legacy unassigned libraries SHALL retain existing membership behavior.

#### Scenario: Eligible set
- **WHEN** all requested sets have a producing flow in the library's project
- **THEN** the existing bulk PUT associates them and returns 204

#### Scenario: Mixed eligible and ineligible sets
- **WHEN** one bulk request includes a set outside the library's producing project
- **THEN** it returns 400 and none of the requested memberships is added

#### Scenario: Shared producing set
- **WHEN** a set has producing flows in two projects
- **THEN** it can join a library in either producing project, but not a third

#### Scenario: Remove after provenance changes
- **WHEN** an existing member no longer has a live producing flow in the library project
- **THEN** the user can still remove that membership without deleting the set

#### Scenario: Existing validation preserved
- **WHEN** a request references an unknown set or an already-associated set
- **THEN** the existing 404 or 400 behavior remains and no partial additions occur

### Requirement: Non-destructive project lifecycle
Project removal SHALL NOT cause this feature to delete library records, document sets, cards, or derivative stores. A library whose project no longer exists SHALL remain accessible through existing unfiltered asset APIs with its recorded assignment, but SHALL NOT be presented as belonging to another project.

#### Scenario: Deleted project
- **WHEN** a library's project is deleted through the existing project API
- **THEN** its library record and set memberships are preserved without automatic reassignment
