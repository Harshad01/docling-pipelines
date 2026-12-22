## ADDED Requirements

### Requirement: Graph operators can be added and configured in the canvas

The canvas SHALL show Knowledge Extraction and Graph Store in a Graph palette category. Their properties panel SHALL show editable fields from the selected operator's metadata, including the settings for the currently selected providers. Changes SHALL use the existing canvas save behavior.

#### Scenario: Open graph operator settings

- **WHEN** an author opens the properties panel for Knowledge Extraction or Graph Store
- **THEN** the panel displays the saved settings using the corresponding input controls and provider fields

#### Scenario: Switch a graph operator provider

- **WHEN** an author selects a different provider
- **THEN** the panel shows settings for the new provider and clears settings for the previous provider in the pending edit
