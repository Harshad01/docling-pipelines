# Spec Delta

## ADDED Requirements

### Requirement: Docling JSON is kept as the structure source
When `additional_formats` contains `json`, the extraction operator SHALL keep writing the full serialized `DoclingDocument` to the existing `content_json` string column for both the `docling_library` and `docling_serve` providers, as upstream already does. No new column or setting SHALL be added for it. The document column SHALL keep the flow's `doc_format` (default `markdown`).

#### Scenario: JSON requested with the library provider
- **WHEN** `extract_operator` runs with provider `docling_library`, `doc_format: doclang` and `additional_formats: ["json"]` on a PDF
- **THEN** the output table SHALL contain the document column with DocLang text and a `content_json` column whose value parses as a `DoclingDocument` with the same page count

#### Scenario: JSON requested with docling-serve
- **WHEN** `extract_operator` runs with provider `docling_serve` and `additional_formats: ["json"]`, and the server returns a JSON artifact (v2) or `json_content` (v1)
- **THEN** `content_json` SHALL hold that document as a JSON string, and the document column SHALL hold the primary format exactly as without JSON

#### Scenario: JSON from docling-serve 1.38.2 validates
- **WHEN** docling-serve 1.38.2 returns a `DoclingDocument` JSON with schema version 1.11
- **THEN** it SHALL validate with the installed docling-core (2.107 or later), and `content_json` SHALL hold it

#### Scenario: JSON not requested
- **WHEN** `additional_formats` does not contain `json`
- **THEN** the operator SHALL NOT add a `content_json` column, and its requests and output SHALL be unchanged from before this change

### Requirement: Missing or invalid requested Docling JSON fails the document
When `additional_formats` contains `json` and a document's JSON is missing, unfetchable, empty, malformed, or not a valid `DoclingDocument`, the extraction operator SHALL record the document in `failed_docs` with a reason naming the problem and SHALL remove it from the output. Because it failed, the incremental metadata SHALL NOT record it as processed, so the next run retries it.

#### Scenario: Requested JSON artifact cannot be fetched
- **WHEN** `additional_formats` contains `json` and, for one document, the v2 JSON artifact URI returns an HTTP error while the primary artifact is fetched
- **THEN** that document SHALL be in `failed_docs` with a reason naming the unfetchable JSON artifact, it SHALL NOT be in the output table, and the other documents SHALL be processed normally

#### Scenario: Requested JSON absent from the response
- **WHEN** `additional_formats` contains `json` and the response has no JSON artifact (v2) or no `json_content` (v1) for a document
- **THEN** that document SHALL be in `failed_docs` with a reason stating that the server returned no JSON

#### Scenario: Requested JSON is malformed
- **WHEN** `additional_formats` contains `json` and the fetched JSON artifact is empty or is not valid JSON
- **THEN** that document SHALL be in `failed_docs` with a reason stating that the JSON is malformed, and the raw artifact text SHALL NOT be written to `content_json`

#### Scenario: Requested JSON is not a compatible DoclingDocument
- **WHEN** `additional_formats` contains `json` and the JSON parses but does not validate as a `DoclingDocument` with the installed docling-core model
- **THEN** that document SHALL be in `failed_docs` with a reason that includes the schema validation error

#### Scenario: Library JSON export fails
- **WHEN** `additional_formats` contains `json`, the provider is `docling_library`, and exporting the converted document to JSON raises an error
- **THEN** that document SHALL be in `failed_docs` with a reason naming the JSON export error, and SHALL NOT appear with `content_json` = `null`

#### Scenario: Failed document is retried on the next run
- **WHEN** a document failed only because its requested JSON was missing or invalid, and the flow runs again on unchanged input
- **THEN** the document SHALL be extracted again, not skipped as already processed

### Requirement: Docling conversion confidence column
The extraction operator SHALL add a nullable `docling_confidence` struct column. The column SHALL hold document-level `mean_grade`, `low_grade`, `mean_score`, `low_score`, `parse_score`, `layout_score`, `table_score` and `ocr_score`, and a `pages` list with the same fields per `page_no`. Confidence SHALL NOT change whether a document succeeds.

#### Scenario: Library provider reports document and page confidence
- **WHEN** `docling_library` converts a 3-page PDF and the Docling library's confidence report has scores for pages 1-3
- **THEN** `docling_confidence` SHALL hold the document-level scores and grades and a `pages` list with three entries whose `page_no` values are 1, 2 and 3

#### Scenario: docling-serve reports per-page confidence
- **WHEN** `docling_serve` returns a response whose `confidence` object has document-level scores and a `pages` map keyed by page number (sent as JSON string keys such as `"1"`, `"2"`)
- **THEN** `docling_confidence` SHALL hold the document-level values and one `pages` entry per map entry, with integer `page_no` 1 and 2

#### Scenario: Older docling-serve without per-page confidence
- **WHEN** `docling_serve` returns a `confidence` object with document-level values and no `pages` map, or an empty one (servers built on docling before 2.140)
- **THEN** `docling_confidence` SHALL hold the document-level values and `pages` SHALL be an empty list

#### Scenario: No confidence report
- **WHEN** the document is a `.txt` file handled without Docling, or the server response has no `confidence` field
- **THEN** `docling_confidence` SHALL be `null` for that document, and the document SHALL be processed normally

#### Scenario: Same column with and without combined entity extraction
- **WHEN** the same documents are extracted once with text extraction only and once with text and entity extraction combined
- **THEN** both runs SHALL produce a `docling_confidence` column with the same type and the same values per document

#### Scenario: Rows stay aligned after a failed document
- **WHEN** three documents are extracted, the middle one fails, and the first and third have different confidence reports
- **THEN** the output SHALL contain two rows, and each row's `docling_confidence` SHALL be the report of that row's own document

#### Scenario: Batch without any confidence report
- **WHEN** every document in a batch has no confidence report
- **THEN** the batch SHALL still contain a `docling_confidence` column of the struct type with all values `null`, so it concatenates with batches that have reports

### Requirement: Missing confidence is never zero
Confidence scores that are NaN or absent SHALL be stored as `null`, never as `0`. Grades SHALL be stored as Docling's strings: `poor`, `fair`, `good`, `excellent` or `unspecified`.

#### Scenario: NaN score stays missing
- **WHEN** a confidence report has `table_score` = NaN and `ocr_score` absent
- **THEN** `docling_confidence.table_score` and `docling_confidence.ocr_score` SHALL be `null`

#### Scenario: Unspecified grade is preserved
- **WHEN** an Office document is converted and Docling reports grades `unspecified` with no scores
- **THEN** `mean_grade` and `low_grade` SHALL be `"unspecified"` and every score SHALL be `null`

### Requirement: Low-quality input count
The extraction operator SHALL count documents whose `docling_confidence.low_grade` is `poor` in the transform metadata key `low_quality_docs`, shown as one short count line in the node summary. It SHALL list them only in run metadata, under `low_quality_documents` (`doc_id`, `doc_name`, `low_grade`). No column SHALL be added, no tuned threshold applied, and no document skipped or failed.

#### Scenario: Poor grade is counted and extraction continues
- **WHEN** a document's confidence report has `low_grade: "poor"`
- **THEN** `low_quality_docs` SHALL count it, `low_quality_documents` SHALL list its `doc_id`, `doc_name` and `low_grade`, and its content SHALL be extracted and passed downstream like any other document

#### Scenario: Other grades and missing confidence are not counted
- **WHEN** a document's `low_grade` is `fair`, `good`, `excellent` or `unspecified`, or it has no confidence report
- **THEN** it SHALL NOT be counted in `low_quality_docs` or listed in `low_quality_documents`

#### Scenario: Uncluttered node summary
- **WHEN** a batch of three documents has two with `low_grade: "poor"` and no failures
- **THEN** the node summary SHALL show one count line for 2 low-quality documents, the per-document list SHALL appear only in run metadata, no new column SHALL be added, and `node_status` SHALL be the same as for a batch with no low-quality documents

### Requirement: Opt-in heading hierarchy setting
The `docling_serve` and `docling_library` provider configurations SHALL accept a boolean `heading_hierarchy` (default `false`). When it is `false` or omitted, request and pipeline options SHALL be identical to those before this change. The setting SHALL NOT add any model call, Docling enrichment or Docling version change.

#### Scenario: Default leaves requests unchanged
- **WHEN** `extract_operator` runs with provider `docling_serve` and `heading_hierarchy` omitted
- **THEN** the convert request SHALL NOT contain `do_pdf_heading_hierarchy`, and all other options SHALL equal those sent before this change

#### Scenario: Invalid value rejected
- **WHEN** `heading_hierarchy` is set to a non-boolean value such as `"yes"`
- **THEN** flow validation SHALL report an error naming `heading_hierarchy`

### Requirement: Heading hierarchy is requested from Docling when enabled
When `heading_hierarchy` is `true`, `docling_serve` SHALL send `do_pdf_heading_hierarchy: true`, and `docling_library` SHALL enable the standard PDF pipeline's heading hierarchy option. If the server rejects the option, the document SHALL fail with the server's error and SHALL NOT be retried without the option.

#### Scenario: Enabled on docling-serve
- **WHEN** `extract_operator` runs with provider `docling_serve` and `heading_hierarchy: true` on a PDF whose headings have numbered outline levels
- **THEN** the convert request SHALL contain `do_pdf_heading_hierarchy: true`, and the returned document MAY contain section headers with levels greater than 1

#### Scenario: Saved setting maps to the docling-serve request field
- **WHEN** a flow saved by the properties panel has `text_extraction.provider_config.heading_hierarchy: true` and provider `docling_serve`
- **THEN** the outgoing convert request options SHALL contain `do_pdf_heading_hierarchy: true` and SHALL NOT contain a `heading_hierarchy` key, because `do_pdf_heading_hierarchy` is the request field name and `heading_hierarchy` is the operator setting name

#### Scenario: Enabled on the library provider
- **WHEN** `extract_operator` runs with provider `docling_library` and `heading_hierarchy: true`
- **THEN** the standard PDF pipeline options SHALL have heading hierarchy inference enabled, and non-PDF formats SHALL convert exactly as without the setting

#### Scenario: Server rejects the option
- **WHEN** `heading_hierarchy: true` is sent to a docling-serve that rejects `do_pdf_heading_hierarchy`
- **THEN** the affected document SHALL be recorded in `failed_docs` with the server's error, and the operator SHALL NOT retry it without the option
