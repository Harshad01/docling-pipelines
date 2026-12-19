# Spec Delta

## ADDED Requirements

### Requirement: Extract operator low quality documents summary count
The Node Summary tab in the read-only canvas run side panel SHALL format and display at most one summary count line for `extract_operator` execution reporting low-quality conversion input (`low_quality_docs`), derived from the count of documents whose Docling conversion quality grade is `poor`.

#### Scenario: Node summary displays low quality docs count
- **WHEN** an `extract_operator` node has completed execution and reports `low_quality_docs` in node metadata
- **THEN** the Node Summary tab displays a single "Low Quality Docs" count line in the execution summary table
