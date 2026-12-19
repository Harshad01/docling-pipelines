# Spec Delta

## ADDED Requirements

### Requirement: Graph Store single-line node summary execution count
The Node Summary tab in the run side panel SHALL format and display at most one concise summary count line for `graph_store` execution (such as total documents stored or revisions published), avoiding multi-line metrics tables in the side panel summary view while full execution metadata remains accessible in the detailed logs.

#### Scenario: Node summary displays single count line for graph store
- **WHEN** a completed `graph_store` node is selected in the read-only canvas run side panel
- **THEN** the Node Summary tab displays at most one formatted count row for the execution run
