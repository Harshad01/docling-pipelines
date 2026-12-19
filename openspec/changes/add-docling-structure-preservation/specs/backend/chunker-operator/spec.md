# Spec Delta

## Purpose

Defines how the `chunker` operator splits extracted documents into chunks: its strategies, configuration validation, the pyarrow input and output schema (including the per-chunk Docling `structure` field), and its transform metadata contract.

## ADDED Requirements

### Requirement: Chunks cut from the Docling JSON document
For local Docling strategies (`hybrid`, `hierarchical`, `page`, provider not `docling_serve`), when a row has `content_json`, the `chunker` SHALL load it with `DoclingDocument.model_validate_json` and SHALL cut that document with Docling's chunker for the configured strategy and settings. Chunk text SHALL be the plain text Docling's chunker produces, not DocLang markup. Each chunk SHALL get a `structure` key looked up from its `meta.doc_items` in the same document. No new setting SHALL be added.

#### Scenario: Docling JSON present
- **WHEN** the `chunker` runs with `chunk_type: "hybrid"` and `doc_format: doclang` on a row whose `content_json` holds the document's `DoclingDocument` as a JSON string
- **THEN** the chunks SHALL be those Docling's `HybridChunker` produces for the `content_json` document with the same settings, `chunk` SHALL contain no DocLang tags, and each chunk SHALL contain `structure`

#### Scenario: Element refs resolve in the JSON document
- **WHEN** a chunk has `structure`
- **THEN** every `structure.elements[].ref` SHALL be the `self_ref` of one of the chunk's `meta.doc_items` and SHALL resolve to an item in that row's `content_json`, so a consumer can render model-facing DocLang from the same document

#### Scenario: Office document with inline formatting and regions
- **WHEN** a DOCX with italic runs and nested lists, or a PPTX with a merged-cell table, is chunked with its `content_json`
- **THEN** its chunks SHALL carry `structure` with `list_info` or `tables` as Docling states them, and the document SHALL be counted in `structure_docs`

#### Scenario: Text inside pictures reaches chunks
- **WHEN** a bill PDF whose text sits inside pictures is extracted through `docling_serve` with `additional_formats: ["json"]` and chunked
- **THEN** the chunk text SHALL contain the text Docling places inside those pictures


### Requirement: Rows without Docling JSON are unchanged
Without a `content_json` value, a row's chunk text and boundaries SHALL be exactly as before this change, and its chunks SHALL hold `structure` = `null`. When the input table has no `content_json` column at all, the output schema SHALL also be exactly as before this change.

#### Scenario: No Docling JSON
- **WHEN** a row has no `content_json` value
- **THEN** its chunk text, boundaries, `chunk_sequence_number` and `start_index` SHALL be identical to those produced before this change, its `structure` SHALL be `null` (or absent when the input has no `content_json` column), and no structure warning SHALL be logged

### Requirement: Unloadable Docling JSON falls back to today's chunking
When a row's `content_json` cannot be loaded as a `DoclingDocument`, the `chunker` SHALL chunk that row from the document column as before this change, SHALL set `structure` = `null` on every chunk of it, SHALL count it in `structure_unparsed_docs`, and SHALL NOT record it as failed. Structure SHALL NOT be derived from the document column.

#### Scenario: Unparseable external JSON
- **WHEN** a row whose `content_json` was not produced by `extract_operator` in this run (a legacy table or an external producer) cannot be loaded as a `DoclingDocument`
- **THEN** the operator SHALL NOT record the document as failed, its chunks SHALL be produced as before this change with `structure` = `null`, and it SHALL be counted in `structure_unparsed_docs`

### Requirement: Hidden content is not chunked
When chunking the `content_json` document, the `chunker` SHALL use Docling's default content layer (body). Items on the `invisible` content layer SHALL appear in neither chunk text nor `structure`.

#### Scenario: Hidden spreadsheet table
- **WHEN** an XLSX `content_json` holds a table on the `invisible` content layer and a visible table
- **THEN** no chunk text SHALL contain the hidden table's cell text, no `structure.elements` or `structure.tables` entry SHALL refer to it, and the visible table SHALL have its `structure.tables` entry

### Requirement: Strategies without structure are unchanged
The `simple` and `semantic` strategies and the remote `docling_serve` chunking provider SHALL NOT read `content_json` or `docling_confidence`, SHALL NOT add a `structure` key, and SHALL produce the same output as before this change.

#### Scenario: Simple, semantic and remote chunking
- **WHEN** the `chunker` runs with `chunk_type` `"simple"` or `"semantic"`, or with `provider: "docling_serve"`, on rows that contain `content_json`
- **THEN** the chunk dictionaries SHALL NOT contain a `structure` key, and `chunk`, `chunk_sequence_number` and `start_index` SHALL equal the values produced before this change

### Requirement: Structure counts in transform metadata
When at least one row in a transform call has `content_json`, the `chunker` transform metadata SHALL include `structure_docs` (documents whose chunks got `structure`) and `structure_unparsed_docs` (documents with `content_json` that could not be loaded, whose chunks got `structure` = `null`). Calls with no `content_json` SHALL add neither key.

#### Scenario: All documents have loadable JSON
- **WHEN** a local `hybrid` call chunks 3 documents and every one has a loadable `content_json`
- **THEN** `structure_docs` SHALL be 3 and `structure_unparsed_docs` SHALL be 0

#### Scenario: Mixed rows
- **WHEN** a call chunks 2 documents with loadable `content_json`, 1 with unloadable `content_json` and 1 without `content_json`
- **THEN** `structure_docs` SHALL be 2 and `structure_unparsed_docs` SHALL be 1

### Requirement: Unloadable JSON warning
When `structure_unparsed_docs` is greater than 0 in a transform call, the `chunker` SHALL log exactly one WARNING for that call naming the count and the reason (JSON cannot be loaded as a `DoclingDocument`). Documents without `content_json` SHALL NOT cause a warning. `node_status` SHALL NOT change.

#### Scenario: Unloadable documents warned once
- **WHEN** a call has 2 documents whose `content_json` cannot be loaded
- **THEN** one WARNING SHALL be logged naming 2 documents and the reason, and `node_status` SHALL be the same as without the warning

#### Scenario: No warning without JSON
- **WHEN** no row in the call has `content_json`
- **THEN** no structure warning SHALL be logged

### Requirement: Chunk structure field with a fixed type
For local Docling strategies with a `content_json` input column, inline `chunked_content` SHALL use one fixed pyarrow struct type for every document and batch. The `structure` value SHALL hold `headings`, `low_grade`, `elements`, `regions`, `tables` and `pages` (see design, "One additive `structure` key per chunk"), using empty lists or `null` for empty data. Chunks without structure SHALL hold `null`. Existing keys SHALL keep their names, meaning and values.

#### Scenario: Stable type across documents
- **WHEN** one transform chunks a document with tables and a document without tables, both with loadable `content_json`, using inline storage
- **THEN** `chunked_content` SHALL have one pyarrow type in which `structure.tables` is a list of the table struct for both rows, the second row's lists SHALL be empty, and concatenating the output with another batch's output SHALL succeed

### Requirement: Structure type follows the input columns
The `chunker` SHALL choose the `chunked_content` type from the input table's columns, not its values: the fixed structure type whenever a `content_json` column is present, whatever its values are, and the type produced before this change when it is absent. The `chunker` SHALL build the column with that explicit type when it assembles inline output and SHALL NOT infer nested types from the values. The step that combines micro-batch outputs SHALL NOT be relied on to reconcile nested types.

#### Scenario: Micro-batch with no loadable JSON beside a structured batch
- **WHEN** a micro-batched run chunks one batch whose rows all have loadable `content_json` and another batch whose input has the `content_json` column but every value is `null` or cannot be loaded
- **THEN** the second batch's chunks SHALL all have `structure` = `null`, both batches' `chunked_content` SHALL have the same pyarrow type, and combining the two batch outputs SHALL succeed with every row kept

#### Scenario: Calls without JSON keep today's schema
- **WHEN** the input table of a transform call has no `content_json` column
- **THEN** `chunked_content` SHALL have exactly the type produced before this change

### Requirement: Chunk structure survives storage and is inert downstream
Memmap storage SHALL write the `structure` key into each chunk JSON object. The `chunker` SHALL accept `content_json` and `docling_confidence` as optional input columns. The `structure` key SHALL NOT change embeddings input or indexed vector-store documents unless a feature mapping names it.

#### Scenario: Memmap storage keeps structure
- **WHEN** the output exceeds `memmap_threshold` and chunks are written to a binary file
- **THEN** each stored chunk JSON object SHALL contain the `structure` key with the same content as inline storage would hold

#### Scenario: Downstream operators unaffected
- **WHEN** `embeddings` and `vectordb` run after a chunker that emits `structure`, with default feature mappings
- **THEN** embeddings SHALL be computed from the same text as before this change (`chunk`, prefixed by `summary` when present), `structure` SHALL be ignored, and the indexed vector-store documents SHALL contain the same fields as before this change

#### Scenario: Summarization enabled
- **WHEN** the `chunker` runs a local Docling strategy with summarization enabled on rows with `content_json`
- **THEN** each chunk dictionary SHALL contain both `summary` and `structure`, and the embeddings input text SHALL be the same as without `structure`

### Requirement: Headings and elements
`structure.headings` SHALL be the heading path Docling gives the chunk, outermost first, or an empty list when the strategy gives none (`page` chunks carry no heading metadata, and none SHALL be synthesized). `structure.elements` SHALL list each of the chunk's `meta.doc_items` in reading order, with its `content_json` `ref` and its `label`.

#### Scenario: Heading path with hierarchy
- **WHEN** a document converted with `heading_hierarchy: true` has the level-2 heading "2.1 Fees" under the level-1 heading "2 Terms", and a chunk holds text under "2.1 Fees"
- **THEN** that chunk's `structure.headings` SHALL be `["2 Terms", "2.1 Fees"]`

#### Scenario: Page chunks have no heading path
- **WHEN** the `chunker` runs with `chunk_type: "page"` on a document with headings, with or without `heading_hierarchy: true`
- **THEN** every chunk's `structure.headings` SHALL be empty, and its section-header items SHALL still appear in `structure.elements`

### Requirement: Provenance in original page coordinates
Each element's `provenance` SHALL list its pages and boxes from `content_json`, in the original page frame with `coord_origin`. Boxes from DocLang's quantized grid SHALL never be emitted. `structure.pages` SHALL list each page the chunk's elements touch, with `width` and `height` from `content_json`.

#### Scenario: Boxes from Docling JSON
- **WHEN** a chunk contains a paragraph that `content_json` places on page 2 at a known box
- **THEN** that element's `provenance` SHALL contain `page_no` 2 and the box exactly as in the JSON (same `l`, `t`, `r`, `b`, `coord_origin`), and `structure.pages` SHALL include page 2 with the JSON page width and height

#### Scenario: DocLang document column, JSON boxes
- **WHEN** the flow's `doc_format` is `doclang` and the row has `content_json`
- **THEN** every box in `structure` SHALL be the JSON box in the original page frame, and no 512-grid coordinate SHALL appear

### Requirement: Table entries once per document
For each item labelled `table`, `structure.tables` SHALL contain exactly one entry per document. The entry SHALL sit on the first chunk in reading order whose elements include the table's ref, and SHALL hold `ref`, `label`, `caption` (or `null`), `num_rows`, `num_cols` and `cells`. Items labelled `document_index` SHALL get no entry.

#### Scenario: Table split across chunks
- **WHEN** a table's text is split over chunks 3, 4 and 5
- **THEN** only chunk 3 SHALL contain the table in `structure.tables`, and chunks 4 and 5 SHALL list the table's ref in `structure.elements`

#### Scenario: Table of contents
- **WHEN** a document contains an item with label `document_index`
- **THEN** its chunk SHALL list the item in `elements` with label `document_index`, and no `structure.tables` entry SHALL exist for it

### Requirement: Table cells with spans and header ancestry
`cells` SHALL list each origin cell once, with its row and column range (Docling offsets, end exclusive), its `column_header`, `row_header` and `row_section` flags, `column_header_path`, `row_header_path` and `section` (see design, "Tables"). The operator SHALL NOT emit an expanded grid and SHALL NOT infer headers that Docling did not flag.

#### Scenario: Merged cell listed once
- **WHEN** a table has a value cell spanning rows 1-2 of column 3
- **THEN** `cells` SHALL contain that cell once with `start_row` 1, `end_row` 3, `start_col` 3, `end_col` 4, and no other entry SHALL repeat it for rows 1-2 of column 3

#### Scenario: Multi-row column headers and row headers
- **WHEN** a table has column-header cell "2024" spanning columns 1-2 above column-header cells "Q1" and "Q2", and row-header cell "Revenue" in row 2
- **THEN** the value cell at row 2, column 1 SHALL have `column_header_path` `["2024", "Q1"]` and `row_header_path` `["Revenue"]`

#### Scenario: Row section
- **WHEN** a row-section cell "Operating costs" starts at row 4 and a value cell is at row 5
- **THEN** that value cell's `section` SHALL be `"Operating costs"`, and the operator SHALL attach no other meaning to it

#### Scenario: Headerless table
- **WHEN** a table has no cell flagged `column_header` or `row_header`
- **THEN** every cell SHALL have empty `column_header_path` and `row_header_path` and `column_header` and `row_header` `false`, while `row_section` and `section` SHALL still reflect Docling's row-section cells

### Requirement: Key-value and form regions
Each element SHALL carry `region_ref`, the ref of its nearest ancestor group labelled `key_value_area` or `form_area`, or `null`. `structure.regions` SHALL list each such region with an element in the chunk, with its `label` and `name`. The operator SHALL NOT pair keys with values.

#### Scenario: Element inside a key-value region
- **WHEN** a JSON document has a `key_value_area` group `#/groups/3` containing texts "Invoice No." and "INV-001"
- **THEN** both elements SHALL have `region_ref` `"#/groups/3"`, and `structure.regions` SHALL contain the entry `{ref: "#/groups/3", label: "key_value_area"}` once

#### Scenario: Element outside any region
- **WHEN** an element has no ancestor group labelled `key_value_area` or `form_area` in `content_json`
- **THEN** its `region_ref` SHALL be `null`, and it SHALL add nothing to `structure.regions`

### Requirement: List nesting, ordinals and lead-in
List items SHALL carry `list_info` with `list_ref`, `depth` (1 for a top-level list), `ordinal` (1-based within its list), `marker` and `enumerated`. `lead_in_ref` and `lead_in_text` SHALL come from the text item directly before the list group among its parent's children, or be `null`. No word lists SHALL be used.

#### Scenario: Nested numbered list with lead-in
- **WHEN** the paragraph "The tenant shall:" is directly followed by an enumerated list whose second item contains a nested bullet list
- **THEN** the second outer item SHALL have `depth` 1, `ordinal` 2, `enumerated` true and `lead_in_text` "The tenant shall:", and the nested items SHALL have `depth` 2 and their own `list_ref`

#### Scenario: List without lead-in
- **WHEN** a list group is the first child of its parent
- **THEN** its items SHALL have `lead_in_ref` and `lead_in_text` `null`

#### Scenario: Non-list element
- **WHEN** an element is not a list item
- **THEN** its `list_info` SHALL be `null`

### Requirement: Checkbox state
Elements labelled `checkbox_selected` SHALL have `checked: true`, elements labelled `checkbox_unselected` SHALL have `checked: false`, and all other elements SHALL have `checked: null`. The operator SHALL NOT link a checkbox to a field.

#### Scenario: Checkbox states
- **WHEN** a form page has one item labelled `checkbox_selected` and one labelled `checkbox_unselected`
- **THEN** the first SHALL have `checked: true`, the second SHALL have `checked: false`, and paragraphs on the same page SHALL have `checked: null`

### Requirement: Per-page Docling confidence on chunks
When `docling_confidence` has per-page entries, each `structure.pages` entry SHALL carry that page's `mean_grade`, `low_grade`, `mean_score` and `low_score`, joined by `page_no`. Missing values SHALL stay `null`. The document grade SHALL NOT be copied into a page, and chunks SHALL NOT be skipped or dropped because of confidence.

#### Scenario: Page confidence joined
- **WHEN** a chunk's elements are on pages 2 and 3, and `docling_confidence.pages` has page 2 `low_grade: "poor"` and page 3 `low_grade: "good"`
- **THEN** `structure.pages` SHALL have page 2 with `low_grade` `"poor"` and page 3 with `low_grade` `"good"`

#### Scenario: Document-level confidence only
- **WHEN** `docling_confidence` comes from an older docling-serve with an empty `pages` list and document `low_grade: "fair"`
- **THEN** every `structure.pages` entry SHALL have `null` grades and scores

#### Scenario: Poor page is still chunked
- **WHEN** a page has `low_grade: "poor"`
- **THEN** its chunks SHALL be emitted with the grade carried, and the document SHALL NOT be recorded as failed or skipped

### Requirement: Chunk page grade
`structure.low_grade` SHALL be the worst `low_grade` among the chunk's `structure.pages` in the order `poor` < `fair` < `good` < `excellent`, ignoring `unspecified` and `null`, or `null` when no page is graded. The document grade SHALL NOT be used for it.

#### Scenario: Chunk page grade
- **WHEN** a chunk's pages have `low_grade` `"poor"` and `"good"`, and another chunk's only page has no per-page entry
- **THEN** the first chunk's `structure.low_grade` SHALL be `"poor"` and the second chunk's SHALL be `null`
