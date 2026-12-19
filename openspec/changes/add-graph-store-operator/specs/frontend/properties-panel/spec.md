# Spec Delta

## ADDED Requirements

### Requirement: Graph Store operator palette registration and parameter definition
The operator palette SHALL expose `graph_store` under the `Storage` category with the label "Graph Store" and an informative description. The parameter definition schema `frontend/public/parameterDefs/graph_store_paramDef.json` SHALL declare all operator configuration parameters matching the backend metadata contract. It SHALL describe `connection` as an optional non-secret label, use the display label "Connection", and provide the placeholder "Leave empty to use the default connection".

#### Scenario: Palette entry rendered in Storage category
- **WHEN** the canvas operator palette is loaded
- **THEN** `graph_store` is listed under the `Storage` category with a storage icon and standard input and output ports

#### Scenario: Parameter definition schema loaded
- **WHEN** a `graph_store` node is instantiated on the canvas
- **THEN** its default configuration properties are initialized from `graph_store_paramDef.json` and the `connection` field appears empty with the label "Connection" and the placeholder "Leave empty to use the default connection"

### Requirement: Graph Store backend configuration and connection panel
The properties panel SHALL provide backend selection (`neo4j` or `file`), an optional non-secret `connection` label (empty when unset, with helper text stating that an entered label must match a server connection pointing to the same database), a required `namespace`, and provider-specific connection fields in node `provider_config`. Secret fields SHALL use the existing Vault input pattern.

#### Scenario: Backend provider selection and connection fields
- **WHEN** the user selects `neo4j` as the graph backend
- **THEN** an unset `connection` is displayed as empty and the panel displays provider-config fields for URI, username, password and optional database
- **AND WHEN** the user selects `file` as the graph backend
- **THEN** an unset `connection` is displayed as empty and the panel displays the provider-config storage path field

#### Scenario: Provider secrets use Vault input
- **WHEN** a provider schema marks a connection field secret-capable
- **THEN** the panel uses `VaultInput` for that field and saves the reference in the node's `provider_config`

#### Scenario: Provider-specific required fields
- **WHEN** a selected backend is missing one of its required connection fields
- **THEN** the panel displays the missing-field error and disables Save until the field is supplied

#### Scenario: File graph path is persistent
- **WHEN** the file backend storage path is `:memory:`
- **THEN** the panel rejects the value and keeps Save disabled

#### Scenario: Required namespace field
- **WHEN** configuring a `graph_store` node
- **THEN** the `namespace` input is marked as required with helper text describing document graph isolation

#### Scenario: Connection label helper text
- **WHEN** configuring a `graph_store` node
- **THEN** the `connection` input displays helper text stating that an entered label must match a server connection pointing to the same database

### Requirement: Graph Store resolution configuration
The properties panel SHALL expose entity resolution settings, including provider-specific embedding config and a bounded `merge_above` input. Secret fields SHALL use the existing Vault input pattern; `embedding_provider_config` SHALL NOT be copied to graph cards.

#### Scenario: Resolution settings toggle and defaults
- **WHEN** the user configures entity resolution for semantic graph deduplication
- **THEN** inputs for embedding provider, model, provider-specific config, and `merge_above` are available with defaults `{}` and `0.88`; the threshold is in `[0, 1]`

#### Scenario: Provider config fields and secrets
- **WHEN** a user selects an embedding provider
- **THEN** the panel displays fields from shared provider metadata, uses Vault input for secret-capable fields, and initializes missing config to `{}`

### Requirement: Graph Store required-field validation gating
The properties panel SHALL require a non-empty `namespace` and `merge_above` within `[0, 1]`. A non-empty `connection` input SHALL match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`. An empty input SHALL be saved as omitted or null. Missing required fields or invalid values SHALL disable Save via `controller.setSaveButtonDisable(true)` and display inline Carbon error messages.

#### Scenario: Missing namespace disables Save
- **WHEN** `namespace` is empty
- **THEN** an inline error is displayed on that input and the Save button is disabled

#### Scenario: Invalid connection label disables Save
- **WHEN** `connection` is non-empty and does not match the label pattern
- **THEN** an inline error is displayed on `connection` and the Save button is disabled

#### Scenario: Empty connection uses the default
- **WHEN** `connection` is left blank or cleared and all other fields are valid
- **THEN** Save is enabled and the saved node omits `connection` or stores null, selecting the default reader connection

#### Scenario: Out-of-bounds `merge_above` threshold disables Save
- **WHEN** `merge_above` is set outside `[0, 1]` or is not a finite number
- **THEN** an inline range error is displayed and the Save button is disabled

#### Scenario: Valid configuration enables Save
- **WHEN** a valid `connection` label, the required fields and valid bounds are supplied
- **THEN** all validation errors clear, the Save button is enabled, and the entered label is saved as `connection`

### Requirement: Graph Store panel accessibility and keyboard navigation
The `graph_store` panel SHALL support keyboard navigation across its form controls, ensure all inputs possess accessible labels linked via `htmlFor` or `aria-label`, and announce validation errors via ARIA live regions.

#### Scenario: Keyboard navigation across form controls
- **WHEN** navigating using Tab and Shift+Tab
- **THEN** focus moves through the backend, Connection, namespace and resolution controls in visual reading order

#### Scenario: Accessible labels and error announcements
- **WHEN** a field receives focus or transitions to an error state
- **THEN** its accessible name and any active validation error message are announced to assistive technologies
