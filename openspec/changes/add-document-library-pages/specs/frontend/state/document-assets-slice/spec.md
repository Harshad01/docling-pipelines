## Purpose

Keep document library and document set records consistent across project lists and detail pages while isolating pending requests and chat sessions.

## ADDED Requirements

### Requirement: Normalized document assets
Redux state SHALL keep libraries keyed by `library_id`, sets keyed by `id`, and project list results as ordered ID lists. Membership IDs SHALL reference the canonical set map. Loading, errors, and pagination SHALL be scoped to the requested project or resource, with unloaded distinct from loaded-empty. Existing flow counts SHALL NOT count libraries or sets.

#### Scenario: Same set in two libraries
- **WHEN** two libraries contain the same set
- **THEN** they reference one canonical set record and retain separate membership lists

#### Scenario: Project switch
- **WHEN** the user switches projects while a list request is pending
- **THEN** rows from the first project never appear under the second project's loading state

### Requirement: Membership invalidation
A successful add/remove SHALL update confirmed membership and invalidate the affected containing-library list and the library member listing that carries each set's `is_derivative_available`. No library-level derivatives cache exists, because no library-level derivatives route exists. A failed mutation SHALL preserve confirmed rows. Library/set detail and list requests SHALL reject stale responses by request identity; cancelling a request SHALL NOT create an error notification.

#### Scenario: Remove refreshes related views
- **WHEN** removing a set succeeds
- **THEN** Overview membership with each member's `is_derivative_available` and the set's containing-library view are refreshed before reuse

#### Scenario: Stale refresh
- **WHEN** an older fetch completes after a newer fetch for the same resource
- **THEN** it cannot overwrite the newer data

### Requirement: Ephemeral chat isolation
Chat state SHALL be keyed by principal and library, with at most one pending turn per session. Query IDs SHALL remain associated with that turn. Session reset or identity/library change SHALL invalidate pending responses and clear transcript state. Query text, evidence, and answers SHALL NOT be stored in browser persistence.

#### Scenario: Identity change during polling
- **WHEN** the signed-in user changes before polling completes
- **THEN** the previous transcript clears and the response cannot be shown to the new user

#### Scenario: Reset with late answer
- **WHEN** an answer arrives after New session
- **THEN** the cleared transcript remains empty
