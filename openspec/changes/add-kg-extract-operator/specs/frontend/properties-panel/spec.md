# Spec Delta

## ADDED Requirements

### Requirement: KG Extract operator palette registration and parameter definition
The operator palette SHALL expose `kg_extract` under the `Extract` category with the label "Knowledge Graph Extraction" and an informative description. The parameter definition schema `frontend/public/parameterDefs/kg_extract_paramDef.json` SHALL declare all operator configuration parameters matching the backend metadata contract.

#### Scenario: Palette entry rendered in Extract category
- **WHEN** the canvas operator palette is loaded
- **THEN** `kg_extract` is listed under the `Extract` category with an extraction icon and standard input/output ports

#### Scenario: Parameter definition schema loaded
- **WHEN** a `kg_extract` node is instantiated on the canvas
- **THEN** its default configuration properties are initialized from `kg_extract_paramDef.json`

### Requirement: KG Extract configuration panel
The properties panel SHALL provide a configuration panel for `kg_extract` nodes exposing about ten settings organized into logical sections: Model Configuration, Column Mappings, and Advanced Extraction Settings. Model Configuration SHALL reuse the shared `ProviderFieldsForm` component to render provider-specific connection and credential inputs (including Vault references for sensitive values) without inventing custom provider UI.

#### Scenario: Panel renders with initial node configuration
- **WHEN** a `kg_extract` node is selected on the canvas
- **THEN** the panel retrieves its existing configuration from the canvas controller and populates all form controls

#### Scenario: Provider selection displays provider fields
- **WHEN** the user selects an LLM provider (such as LiteLLM or watsonx)
- **THEN** `ProviderFieldsForm` renders the corresponding connection and authentication fields with masked inputs for credentials and Vault reference toggles

#### Scenario: Column mappings and extraction parameters
- **WHEN** configuring extraction inputs and tuning bounds
- **THEN** inputs for `chunks_column` (default `chunked_content`), `entities_column` (default `entities`), `document_type_column` (default `document_type`), `context_chars` (default 300), `max_output_tokens` (default 2048), `temperature` (default 0), and `batch_chars` (default 8000) are displayed with descriptive helper text and localized labels

### Requirement: KG Extract required-field validation gating and value range checks
The properties panel SHALL validate required configuration parameters and numerical ranges before enabling the panel Save action. Missing required fields (such as `model_name` or `provider`) or out-of-range numerical values SHALL disable the Save button via `controller.setSaveButtonDisable(true)` and display inline Carbon error messages.

#### Scenario: Missing required model name disables Save
- **WHEN** the `model_name` field is empty
- **THEN** the field is marked invalid with an inline error message and the Save button is disabled

#### Scenario: Out-of-range temperature or batch characters
- **WHEN** the user inputs a temperature outside `[0, 1]` or a non-positive integer for `batch_chars` or `max_output_tokens`
- **THEN** the offending input displays an inline range error and the Save button is disabled

#### Scenario: Valid configuration enables Save
- **WHEN** all required fields have valid values within allowed ranges
- **THEN** all error indicators clear and the Save button is enabled

### Requirement: Upstream Docling JSON flow validation warning
The panel SHALL show the selected KG node's configured-JSON-production warning from backend flow validation as an advisory Carbon notification. It SHALL NOT infer JSON production from a declared `content_json` feature. Feature display SHALL use the existing `input_features` map key. The warning SHALL NOT disable Save when required settings are valid, and runtime missing-structure warnings SHALL remain separate.

#### Scenario: JSON feature declared but output not configured
- **WHEN** upstream FEATURES declares `content_json` while backend flow validation finds that effective `additional_formats` does not request `json`
- **THEN** the selected KG node shows the returned configuration warning despite the feature declaration

#### Scenario: Configured JSON output clears the warning
- **WHEN** upstream JSON output is enabled and the next flow validation returns no configuration warning for the KG node
- **THEN** its configuration warning clears without asserting that all runtime rows have valid structure

#### Scenario: Actual feature map key
- **WHEN** the panel reads the selected node's available feature display data
- **THEN** it reads `nodeFeatureMap[nodeId].input_features`, and the presence of `content_json` there does not suppress a configured-production warning

#### Scenario: Advisory warning does not gate valid settings
- **WHEN** the KG settings are valid but backend flow validation cannot confirm configured JSON production
- **THEN** Save stays enabled and the accessible advisory warning explains the potential loss of native structure

### Requirement: KG Extract panel accessibility and keyboard navigation
The `kg_extract` panel SHALL support full keyboard navigation across all form controls, ensure every input has an accessible label linked via `htmlFor` or `aria-label`, and announce validation and warning messages via ARIA live regions.

#### Scenario: Keyboard navigation across form controls
- **WHEN** navigating the panel using Tab and Shift+Tab keys
- **THEN** focus moves predictably through all form inputs, dropdowns, toggles, and tooltips in logical visual order

#### Scenario: Accessible labels and error announcements
- **WHEN** an invalid value is entered or a field is focused
- **THEN** the accessible name, current value, helper text, and any validation error are announced to assistive technologies
