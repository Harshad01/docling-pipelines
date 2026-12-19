## ADDED Requirements

### Requirement: Project document libraries section
The project page SHALL show a Document libraries section alongside its existing flows, populated by `GET /api/document-libraries?project_id=:id`. It SHALL show library names and descriptions, with names linking to library Overview with project context. Refresh and pagination SHALL preserve the project filter. Existing flow actions and counts SHALL retain their meaning.

#### Scenario: Project-scoped rows
- **WHEN** libraries exist in two projects
- **THEN** the current project's section lists only its libraries and links each to its Overview

#### Scenario: Empty or failed section
- **WHEN** the library request succeeds empty or fails
- **THEN** the section shows respectively a no-libraries state or an error with retry, while loaded flows remain usable

#### Scenario: Loading section
- **WHEN** the project libraries request is pending
- **THEN** its table shows a loading skeleton without rows from the previously selected project

### Requirement: Document set navigation inside a project
Library membership tables SHALL link document-set names to `/ui/document-sets/:id?project_id=:project_id`. Library and set breadcrumbs SHALL return to the originating project. The section and links SHALL use semantic headings, table column labels, and keyboard-operable controls with visible focus.

#### Scenario: Inspect a set
- **WHEN** a user activates a set name in a project's library
- **THEN** its detail page opens with the same project context and a working project breadcrumb

#### Scenario: Keyboard navigation
- **WHEN** a user navigates the Document libraries section with the keyboard
- **THEN** refresh, pagination, and library links have accessible names and visible focus
