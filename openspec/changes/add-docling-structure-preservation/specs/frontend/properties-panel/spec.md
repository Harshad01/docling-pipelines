# Spec Delta

## ADDED Requirements

### Requirement: Extract operator heading hierarchy configuration
The `extract_operator` properties panel SHALL provide a `heading_hierarchy` boolean toggle under provider configuration for both `docling_serve` and `docling_library` text extraction providers, defaulting to `false`, and SHALL save it as `text_extraction.provider_config.heading_hierarchy` for both providers. The panel SHALL NOT save `do_pdf_heading_hierarchy`; that name exists only in the outgoing docling-serve request, which the backend builds from `heading_hierarchy`.

#### Scenario: Heading hierarchy toggle defaults to off
- **WHEN** the `extract_operator` properties panel is opened without an existing `heading_hierarchy` configuration
- **THEN** the Heading Hierarchy toggle is displayed in the provider configuration section and defaults to `false`

#### Scenario: Toggling heading hierarchy on Docling Serve saves the operator setting
- **WHEN** the provider is `docling_serve` and the user enables the Heading Hierarchy toggle
- **THEN** `text_extraction.provider_config.heading_hierarchy` SHALL be `true`, and `provider_config` SHALL NOT contain `do_pdf_heading_hierarchy`

#### Scenario: Toggling heading hierarchy on Docling Library saves the operator setting
- **WHEN** the provider is `docling_library` and the user enables the Heading Hierarchy toggle
- **THEN** `text_extraction.provider_config.heading_hierarchy` SHALL be `true`

### Requirement: Extract operator JSON format selection for both providers
The panel SHALL show the existing Additional Formats checkboxes for both providers, not only for `docling_library`, and SHALL save the selected formats, including `json`, as `text_extraction.provider_config.additional_formats` for both providers, because the backend reads that key for both. No new format control SHALL be added.

#### Scenario: Selecting JSON on Docling Serve is saved
- **WHEN** the provider is `docling_serve` and the user checks `json` in the Additional Formats checkboxes
- **THEN** `text_extraction.provider_config.additional_formats` SHALL include `"json"`, and reopening the panel SHALL show `json` checked

#### Scenario: Selecting JSON on Docling Library is saved
- **WHEN** the provider is `docling_library` and the user checks `json` in the Additional Formats checkboxes
- **THEN** `text_extraction.provider_config.additional_formats` SHALL include `"json"`, instructing the backend to emit `content_json` for downstream chunking and graph extraction

#### Scenario: Unchecking JSON removes it
- **WHEN** `additional_formats` contains `"json"` and the user unchecks `json`
- **THEN** `text_extraction.provider_config.additional_formats` SHALL no longer contain `"json"`, and the other selected formats SHALL be kept

### Requirement: Chunker operator structure preservation configuration passivity
The `chunker` properties panel SHALL NOT introduce any new configuration toggles or parameters for structure preservation. The chunker automatically inspects the input table for `content_json` and cuts chunks directly from the Docling JSON document when available.

#### Scenario: Chunker properties panel has no structure preservation setting
- **WHEN** a `chunker` node's properties panel is opened
- **THEN** the panel renders standard chunking strategy and size controls without additional structure-preservation toggles
