# Design

## Context

Facts checked against the current repository (`pyproject.toml` pins `docling[rapidocr]==2.150.1` and platform extras;
`uv.lock` locks `docling` 2.150.1 and `docling-core` 2.108.0) and historical pre-merge inspections (upstream main
branch, a separate test environment with `docling` 2.130 / `docling-core` 2.96, and an earlier repository lock of
`docling` 2.142.1 / `docling-core` 2.104.0):

| Fact | Where |
|---|---|
| The chunker builds its `DoclingDocument` from DocLang (`DocLangDocDeserializer`) or Markdown (`MarkdownDocumentBackend`) only. `content_json` is never read. | `functional/chunker.py` `_docling_split_text`, `_create_docling_document_from_doclang` |
| A DocLang deserialization failure falls back to Markdown with one warning log line. | `chunker.py` `_create_docling_document_from_doclang` |
| Chunk dictionaries hold only `chunk`, `chunk_sequence_number`, `start_index` (+ `summary`). `start_index` falls back to `idx * chunk_size`. | `chunker.py` `_build_chunk_dicts`, `_docling_split_text` |
| `content_json` is produced only when `additional_formats` contains `json`, for both providers. It is a JSON string. | `operator_utils.py` (library), `docling_serve_adapter.py` v1/v2 mapping |
| Extraction results are assembled into columns in **two** places, each keeping only primary text, requested formats and page metadata: `TextExtractionPort` (per-result accumulator and `_apply_extracted_content`), used when `ExtractOperator` delegates to `text_adapter.transform`; and the combined text+entity streaming path inside `ExtractOperator`, which collects formats, removes failed positions and adds columns itself. A new result key is not kept by either unless added explicitly. | `ports/outbound/text_extraction.py` `_apply_extracted_content` and result accumulator; `extract_operator.py` streaming assembly |
| A requested JSON that fails to decode (serve) or to export (library) is passed on as the raw text or `None`, with a log line only. | `docling_serve_adapter.py` v2 JSON re-dump `except`; `operator_utils.py` additional-format export `except` |
| A secondary v2 artifact (e.g. JSON) that cannot be fetched is skipped with a log line; a missing v1 `json_content` is skipped without one. | `docling_serve_adapter.py` `_extract_from_v1_response`, `_extract_from_v2_response` |
| Incremental runs remove failed documents from the processed record, so they are retried; successful documents are skipped while unchanged. | `incremental_metadata/.../incremental_update_service.py` `delete_failed_doc` |
| The upstream serve adapter has no picture-text recovery and no confidence mapping. | `docling_serve_adapter.py` |
| docling-serve responses carry `confidence: ConfidenceScores` (parse/layout/table/ocr/mean/low scores, mean/low grade, NaN → null). It is present on the inline `ConvertDocumentResponse` and on each presigned `DocumentArtifactItem`. From docling 2.140 the model also has `pages: dict[int, ConfidenceScores]` (per-page). In docling 2.100–2.132 it is document-level only. Historical checks covered 2.130–2.142.1 (2.142.1 had `pages`); the current lock has `docling` 2.150.1 (rechecked in task 1.5), and the reference server's docling 2.151.1 was not inspected. | `docling/datamodel/service/responses.py` (historical: 2.130, 2.132 without `pages`; 2.140.0, 2.142.1 with it; current lock: 2.150.1) |
| The library returns `ConversionResult.confidence: ConfidenceReport`, document-level scores plus `pages: dict[int, PageConfidenceScores]`. Grades: `poor`, `fair`, `good`, `excellent`, `unspecified`. | `docling/datamodel/base_models.py` 609, 687 |
| docling-serve accepts `do_pdf_heading_hierarchy` (default false; levels from bookmarks, numbering, font style). The library option is `heading_hierarchy_options.enabled` on the PDF pipeline options. A test conversion on docling-serve 1.38.2 changed heading levels from `[1]` to `[1,2]` with the option on. | `docling/datamodel/service/options.py` 500; `pipeline_options.py` 2186 |
| `HybridChunker`, `HierarchicalChunker` and `PageChunker` all yield `DocChunk` with `meta.doc_items`. Only the first two set `meta.headings`; `PageChunker` sets `headings=None`. | `docling_core/transforms/chunker/*.py` |
| `TableCell` carries `start/end_row_offset_idx`, `start/end_col_offset_idx`, `row_span`, `col_span`, `column_header`, `row_header`, `row_section`, `bbox`. `TableData.table_cells` lists each origin cell once; `grid` repeats a merged cell in every position it covers. | `docling_core/types/doc/items/table/table_data.py` |
| `GroupLabel` has `key_value_area` and `form_area`. `ListItem` has `enumerated` and `marker`. `DocItemLabel` has `checkbox_selected` / `checkbox_unselected`. | `docling_core/types/doc/labels.py`, `items/text.py` |
| Historically, `docling-core` 2.104 rejected a `DoclingDocument` JSON from docling-serve 1.38.2 with "Doc version 1.11.0 incompatible"; `docling-core >= 2.107` loads schema 1.11, and the current lock (`docling-core` 2.108.0) already satisfies that minimum (verified by task 1.12's regression check). | `DoclingDocument` version check on load |
| A DocLang round trip (`DocLangDocDeserializer`) changes items: every `key_value_area` / `form_area` group is lost, DOCX italic or bold runs become `inline` groups, PPTX `paragraph` items come back as `text`, formulas come back as `text` inside new `inline` groups. Furniture, pictures, tables, checkboxes and list items keep their counts. | historical measurement on 25 converted documents (PDF, image, DOCX, PPTX, XLSX), docling-core 2.96 |
| Docling chunkers serialize only the default content layer (body); items on the `invisible` layer (for example a hidden XLSX table) are not in chunk text. | `docling_core` serializer `layers` default (expected from historical source inspection; task 2.8 verifies it on the locked `docling-core` 2.108.0) |
| Vector stores index only the features in `feature_mappings`; defaults map only primary, vector and mandatory features. `vectordb_operator` copies extra chunk keys into the row dict, but adapters ignore unmapped keys. Embeddings build their text from `chunk`, prefixed by `summary` when present (`_build_chunk_text_for_embedding`). Memmap files store each chunk dictionary as JSON. | `vectordb/metadata_fetcher.py` `compute_default_feature_mappings`; `opensearch/` and `milvus/batch_processor.py` `prepare_document`; `memmap_file_utils.py` `write_chunks_to_file`; `embeddings_operator.py` `_build_chunk_text_for_embedding` |

This change carries the Docling structure that knowledge-graph extraction needs (tables, regions, lists, checkboxes,
boxes and confidence). Heading hierarchy inference is opt-in, so default requests do not change.

## Goals / Non-Goals

**Goals**
- Docling JSON (`content_json`, already produced by `additional_formats: ["json"]`) is both the chunk source and
  the structure source when it is present.
- Each chunk carries what Docling states about it, in one additive field, read by code, with honest empty values.
- No silent degradation: a document whose JSON cannot be loaded is counted and warned about.
- Flows without `content_json` behave exactly as today: same chunk text, boundaries and schema.
- Acceptance: the change is evaluated against the project's evaluation set before and after (graph numbers and
  answers) and must not reduce quality. Passing the structure fixtures alone does not accept the change (task 5.4).

**Non-Goals**: see proposal.md. In short: no facts, no pairing or header inference, no LLM, no enrichment, no
upgrade, no vector-store change.

## Decisions

### One additive `structure` key per chunk, with a fixed pyarrow type

All new data lives under a single key `structure` in each chunk dictionary. It does not use parallel columns.

- One key cannot collide with columns that `vectordb_operator` copies into the row dict (`name`, `page_count`, ...).
- Chunk-level data travels with the chunk through memmap storage and branch/merge.
- The type is a module constant (`CHUNK_STRUCTURE_TYPE`). Inline output is built with that explicit type. Inferring
  the type would yield `null`-typed lists for documents without tables, and those cannot be concatenated with
  documents that have them.
- Nested type normalization happens in one place: the chunker, when it assembles the inline `chunked_content`
  column (`_finalize_table`). The step that combines micro-batch outputs concatenates with
  `promote_options="default"`, which only fills whole missing columns or null-typed columns and does not reconcile
  differing struct fields, so it is not relied on.
- The type decision follows the input table's columns, not its values. When the input has a `content_json` column,
  every batch uses `CHUNK_STRUCTURE_TYPE`, even a batch in which every value is `null` or cannot be loaded (all its
  chunks get `structure = null`). In a flow that requests JSON, `extract_operator` writes the `content_json` column
  in every batch it outputs, because a document whose requested JSON is missing fails, so every row kept has JSON.
  An all-null batch therefore concatenates with a structured batch. When the input has no `content_json` column, the
  type is today's type.

```text
structure: struct<                       -- null when the row's content_json cannot be loaded
  headings: list<string>                 -- heading path, outermost first (DocChunk.meta.headings); empty for `page`
  low_grade: string (nullable)           -- worst per-page low_grade of the chunk's pages (see "Confidence")
  elements: list<struct<
      ref:        string                 -- Docling self_ref, e.g. "#/texts/12"
      label:      string                 -- DocItemLabel value
      provenance: list<struct<page_no: int32, l: float64, t: float64, r: float64, b: float64, coord_origin: string>>
      region_ref: string (nullable)      -- nearest key_value_area / form_area ancestor group
      list_info:  struct<list_ref: string, depth: int32, ordinal: int32, marker: string, enumerated: bool,
                         lead_in_ref: string (nullable), lead_in_text: string (nullable)> (nullable)
      checked:    bool (nullable)        -- true/false for checkbox labels, else null
  >>
  regions:  list<struct<ref: string, label: string, name: string (nullable)>>
  tables:   list<struct<
      ref: string, label: string, caption: string (nullable), num_rows: int32, num_cols: int32,
      cells: list<struct<
          text: string, start_row: int32, end_row: int32, start_col: int32, end_col: int32,
          column_header: bool, row_header: bool, row_section: bool,
          column_header_path: list<string>, row_header_path: list<string>, section: string (nullable)
      >>
  >>
  pages:    list<struct<page_no: int32, width: float64 (nullable), height: float64 (nullable),
                        mean_grade: string (nullable), low_grade: string (nullable),
                        mean_score: float64 (nullable), low_score: float64 (nullable)>>
>
```

Rejected: several top-level chunk keys (`headings`, `pages`, ...). They collide with row columns in vectordb, and
they are harder to keep typed.

### Chunk the `content_json` document

- **No new chunker setting.** The chunker reads the existing `content_json` column when it is present. Upstream
  extract already produces it with `additional_formats: ["json"]` (`TextExtractionPort._apply_extracted_content`;
  `docs/operators/extract/extract_operator_readme.md`, `additional_formats`).
- **With `content_json`**, per document:
  1. Load it with `DoclingDocument.model_validate_json(content_json)`. The extract step stores it as a JSON string,
     and fresh extractor output is valid, because a missing or invalid requested JSON fails the document (see "A
     missing or invalid requested JSON fails the document").
  2. Docling's own chunker for the configured strategy (`hybrid`, `hierarchical`, `page`) cuts that document, with
     the same chunker settings as today.
  3. Each chunk's `meta.doc_items` point into that same document. `structure` is looked up from them and their
     ancestors in it: cells, regions through parent groups, list ancestry, page and box, page sizes. The structure
     builder runs inside the chunk loop (the loop over `chunker.chunk(dl_doc=...)` in `_docling_split_text`), while
     the Docling `DocChunk` object and the loaded document still exist. The loop turns each chunk into a plain
     document with text and metadata and keeps no `DocChunk` afterwards, so structure cannot be built later.
- **Chunk text** is the plain text Docling's chunker produces for the chunk (its chunking serializer, plus
  `contextualize` when that is on). It is not DocLang markup. Consumers that need model-facing DocLang render it
  from `content_json` through the element refs.
- **Without `content_json`** the chunker behaves exactly as today: it builds its document from the document column
  in the flow's `doc_format`, there is no `structure` key and no warning. Flow validation warns when KG operators
  are used without `content_json`; that check belongs to those operators (`add-kg-extract-operator`), not to the
  chunker.
- **A `content_json` that cannot be loaded** can only come from a legacy or external row. That document is chunked
  as today from the document column, gets `structure = null` on every chunk and is counted.
- **Do not add** a new extract column or setting for JSON.

Rejected:
- Chunking the document column (DocLang or Markdown) and matching its items to the JSON items. The round trip
  changes items (Context: groups lost, inline groups added, labels changed), so an all-or-nothing match left whole
  documents without structure: every form or invoice, formatted DOCX, PPTX, formula-heavy papers. A partial match
  could attach structure to the wrong text.
- Fallback structure from DocLang or Markdown. DocLang loses original boxes and regions, Markdown loses pages, and a
  second source would need a `source` field and a degradation warning on every Markdown flow.

Consequence: in flows that add `content_json`, chunk text and boundaries come from the JSON document and can differ
from today's chunks of the document column. Flows without it are unchanged. The quality gate (task 5.4) covers this.

Reporting, only when a transform call has at least one `content_json` value:
- `structure_docs` and `structure_unparsed_docs` in the transform metadata. They are per transform call; a run's
  totals are the sums over its calls.
- One WARNING per call when `structure_unparsed_docs > 0`, naming the count and the reason (JSON cannot be loaded).
- Node status is not changed.

### Content layers: hidden content is not chunked

- The chunker uses Docling's default content layer (body), as Docling's chunkers do. Items on the `invisible` layer
  (for example a hidden spreadsheet table) are in neither chunk text nor `structure`, so no fact is read from
  content the reader never sees.
- Furniture (page headers and footers) follows the same default and gets no special handling here.

### Reading order and thread ids

- Docling's reading order is kept; nothing is reordered by geometry.
- DocLang shows interleaved columns with `thread` ids. If the Docling JSON items carry a thread id (task 1.1
  checks), `elements` gains a nullable `thread_id: string`, copied as is. If the JSON has none, no field is added.

### Tables: origin cells once, header ancestry by geometry of the grid

- An **origin cell** is one actual cell as Docling detected it; a merged cell is one origin cell covering several
  grid positions. Ranges are Docling offsets with exclusive ends (`start_row` 1, `end_row` 3 = rows 1 and 2).
- Cells come from `TableData.table_cells`, never from `grid`. A merged cell appears once, with its full row/column
  range. Consumers must not expand it: summing an expanded grid counts one value several times.
- `column_header_path`: texts of `column_header` cells above the cell whose column range overlaps the cell's column
  range, top to bottom. Each origin cell is listed once.
- `row_header_path`: texts of `row_header` cells left of the cell whose row range overlaps the cell's row range, left
  to right.
- `section`: text of the nearest `row_section` cell whose start row is at or above the cell's start row, or `null`.
  It is a structural fact, not a "total".
- Headerless tables keep empty paths. No header is inferred here; reading headerless tables with a model belongs to
  `add-kg-extract-operator`.
- Each table appears in `tables` on exactly one chunk per document: the first one, in reading order, whose elements
  contain the table's ref. Later chunks still list the ref in `elements`, so consumers can find the table.
- Only items with label `table` get a `tables` entry. A table of contents (label `document_index`) keeps its label in
  `elements` but gets no entry, so code never turns a table of contents into rows.
- Rich cells (`RichTableCell`) contribute their `text` only (risk below).

### Regions, lists and checkboxes carry Docling's own structure, nothing more

- `region_ref` is the nearest ancestor group with label `key_value_area` or `form_area`. `regions` lists every
  region that has an element in the chunk, with `name` = the group's `name` when it has one. No key/value pairing
  is done here.
- `list_info` for `list_item` elements:
  - `list_ref` is the parent list group.
  - `depth` counts list-group ancestors, starting at 1.
  - `ordinal` is the 1-based position among list items of the same group.
  - `marker` and `enumerated` come from `ListItem`.
  - `lead_in_ref` / `lead_in_text` are the item directly before the list group among its parent's children, when
    that item is a text-like item. This is a structural rule, not a word list.
- `checked` is `true` for `checkbox_selected`, `false` for `checkbox_unselected` and `null` otherwise. Linking a
  checkbox to its field is not done here.
- Checkboxes are in scope even if forms are rare in the first evaluation documents: they cost one field and no extra
  call.

### Confidence: carried, never invented

- `extract_operator` adds `docling_confidence` (struct below). Scores that are NaN or absent are stored as `null`.
  Grades are stored as Docling's strings, including `unspecified`.

  ```text
  docling_confidence: struct<
    mean_grade: string, low_grade: string,
    mean_score: float64, low_score: float64, parse_score: float64, layout_score: float64,
    table_score: float64, ocr_score: float64,                          -- all nullable
    pages: list<struct<page_no: int32, mean_grade: string, low_grade: string, mean_score: float64,
                       low_score: float64, parse_score: float64, layout_score: float64,
                       table_score: float64, ocr_score: float64>>
  > (nullable)
  ```

- `docling_library` fills document level and `pages`.
- `docling_serve` fills document level from the response's `confidence`, and `pages` from `confidence.pages`. The
  page keys arrive as JSON strings and are converted to `int32` `page_no`. `pages` is empty only when the server
  omits the map (docling before 2.140). That is a server limit; the operator does not work around it.
- The value is `null` when there is no report (plain-text files, a server without the field).
- The chunker joins `pages[].*` onto `structure.pages` by `page_no`. With no per-page entry the values stay `null`.
  A chunk never takes the document grade as its page grade.
- `structure.low_grade` is the chunk's page grade: the worst `low_grade` among its `structure.pages`, in Docling's
  order `poor` < `fair` < `good` < `excellent`. `unspecified` and `null` are ignored; with no graded page it is
  `null`. Consumers use it to say that a chunk came from a weak page.

### A missing or invalid requested JSON fails the document

When `additional_formats` contains `json` and the JSON does not arrive, is empty, does not parse, or does not
validate as a `DoclingDocument` with the locked docling-core model, the document fails with a reason naming the
problem (missing, unfetchable, malformed, or the validation error for an incompatible schema). This is the same
rule upstream already applies to a missing primary format. Validation happens in the extraction adapters, once,
before the result leaves the port; it replaces today's "keep the raw text on decode error" and "export error
→ `None`" paths for JSON only. Other secondary formats keep today's behaviour.

- Why: incremental runs retry only failed documents (`IncrementalUpdateService.delete_failed_doc`). A document that
  "succeeded" without JSON would be recorded as processed and skipped on every later run while unchanged, so it
  would keep no structure until the file changed or `force_ingest` was used.
- Rejected: succeed with `content_json = null` plus a `json_missing_docs` counter. That reports the loss once, then
  makes it permanent.
- The chunker's warned fallback on unloadable `content_json` (see "Chunk the `content_json` document") stays, but it is only for rows that did not
  come from this extractor (legacy tables, external producers). Fresh extractor output never reaches it.
- Cost: a transient artifact fetch error fails a document whose text was fine, until the next run retries it.
  A server that cannot produce JSON fails every document loudly, which is correct for a flow that asked for JSON.

### Low-quality input count

- A document counts as low-quality input when its `docling_confidence.low_grade` is `poor`, Docling's own grade.
  There are no tuned thresholds, no word lists and no own readability score. Missing or `unspecified` grades are
  not counted.
- Node summary: one short count line, from `low_quality_docs`. It stays uncluttered: no per-document lines.
- Details only in run metadata: `low_quality_documents`, a list of `{doc_id, doc_name, low_grade}`.
- **No column.** The grade is already on each row in `docling_confidence`, and each chunk carries its page grade in
  `structure.low_grade`.
- Extraction still runs. The document is not skipped or failed, and `node_status` does not change.
- Chunks keep per-page grades (see "Confidence"), so consumers can see which pages are poor.
- `low_grade` (the worst part of the document) is used rather than `mean_grade`: one unreadable page is already bad
  input for the facts read from it.
- Known limit: a document known to be broken (garbage characters, a repeated table) grades `fair` (low score 0.586,
  parse score 0.3), not `poor`, so it is not counted. No threshold is set now; it is calibrated in evaluation
  (task 5.4) against documents like this one.

### `heading_hierarchy`

- `provider_config.heading_hierarchy: bool = false`, on both provider configs. This is the only saved name; the
  properties panel saves it for both providers and never saves `do_pdf_heading_hierarchy`.
- `docling_serve`: sends `do_pdf_heading_hierarchy: true` only when the setting is true. The key is absent otherwise,
  so default requests are byte-identical to today.
- `docling_library`: sets the PDF pipeline's `heading_hierarchy_options.enabled = True` on the standard pipeline when
  the setting is true.
- If the server rejects the option (an older server), the document fails with the server's error. There is no
  silent retry without it.

### Composition with add-docling-chunker-upgrades

That change adds `hierarchical` and `page`, `contextualize` and Docling flags, and keeps the chunk schema
`chunk, chunk_sequence_number, start_index`. Its non-goal is to not change that schema. This change extends it:

- The structure builder takes any `DocChunk` (all three Docling strategies) and the `content_json`
  `DoclingDocument` it was cut from (see "Chunk the `content_json` document").
  It runs after chunking and before `_build_chunk_dicts`. It does not care which `BaseChunker` produced the chunk.
- `contextualize` changes only the `chunk` text. `structure.headings` is the same either way.
- `start_index` keeps that change's best-effort meaning. Exact positions come from `elements[].provenance`.
- That change's remote `hierarchical` path and the existing remote `hybrid` path produce no `structure` key
  (non-goal).
- Both changes ADD requirements to `backend/chunker-operator` under distinct names. Archive order:
  `add-docling-chunker-upgrades` first. If it is not merged, this change applies to `hybrid` only, and the
  `hierarchical`/`page` scenarios become inactive.

### DDD and operator layering

There are no domain, application or adapter changes in `core/assets/` or `core/job_management/`.

- Inside the extract operator's hexagon, confidence and heading-hierarchy mapping stay in the outbound text-extraction
  adapters (`docling_adapter.py`, `docling_serve_adapter.py`). The adapter result dictionary gains one key
  (`docling_confidence`).
- That key is carried through **both** assembly paths (see Context): `TextExtractionPort`'s per-result accumulator
  and `_apply_extracted_content` (non-streaming), and `ExtractOperator`'s combined text+entity streaming assembly.
  Both drop failed positions from the confidence list exactly as they do for formats, and both add the column with
  the explicit struct type, so an all-`null` batch still has the right type. No new abstraction: one more list
  beside the existing format lists in each path.
- The structure builder is one pure module (`functional/chunk_structure.py`). It contains static functions from
  (`DoclingDocument`, `DocChunk`, confidence pages) to a `structure` dict and makes no I/O. The chunker calls it.

### Operator contract (upstream skill `docpipe-operator-development`)

Both operators already exist, ship from `src/docpipe` and stay built-in. The skill's contract applies to every part
this change touches:

| Contract item | `extract_operator` (`ExtractOperator`) | `chunker` (`ChunkerOperator`) |
|---|---|---|
| Class attributes | Unchanged: `short_name`, `category` Extract, `owner = DocpipeConstants.OWNER_DOCPIPE` | Unchanged: `short_name`, `category` Functional, `owner = DocpipeConstants.OWNER_DOCPIPE` |
| `transform()` | Still returns `tuple[list[pa.Table], dict]`; metadata starts from `create_base_metadata` | Same |
| `get_metadata()` (static) `FEATURES` | Add `docling_confidence` (struct, `AVAILABLE_FOR_VECTOR_DB: False`, no `MANDATORY` tag). No other new column (structure comes from `content_json`; the low-quality grade is already in `docling_confidence`). `content_json` stays as declared | Add `structure` as a chunk-level feature (struct, `AVAILABLE_FOR_VECTOR_DB: False`, no `MANDATORY` tag), so `compute_default_feature_mappings` never maps it |
| `get_metadata()` `ATTRIBUTES` | Add `heading_hierarchy` (bool, optional, default `false`, description) for both provider configs; the default matches `__init__` and the Pydantic config models | None added |
| `get_required_features()` | Unchanged | Unchanged (`content`). `content_json` and `docling_confidence` are optional inputs, read only when present |
| `validate()` | `heading_hierarchy` must be a boolean; error names the key | No new rule. The warning for KG flows without `content_json` belongs to the KG operators |
| Registration | Already in `DOCPIPE_OPERATORS`; no registry change. Verified with `docling-pipelines --list-operators --verbose` (new attribute and features visible) | Same (new feature visible) |
| Ports | No new port. Confidence and heading options stay in the existing outbound text-extraction adapters | No port: the structure builder is pure code with no LLM, storage or external call |
| Row-level outcomes | Missing/invalid JSON uses `record_failed_document`; low-quality input is counted, never a skip or failure | Unloadable `content_json` gives today's chunks with `structure = null`, counted and warned, never a skip or failure; existing failure accounting unchanged |
| Empty input | Zero-row input behaves as before. When a new column is added it uses its explicit type, never inference | Zero-row input behaves as before. Chunk lists that are built use the explicit struct type |
| Keyword-only params | Every new function or method with 2+ parameters (excluding `self`/`cls`) uses `*` | Same; `chunk_structure.py` functions are `@staticmethod` and keyword-only |
| Logging | `get_logger()`, `%s` arguments, no f-strings, ASCII only, `extra=self.common_log_arguments`; never logs document content or JSON bodies | Same; the unloadable-JSON warning logs counts and reasons only |
| Docs | `docs/operators/extract/extract_operator_readme.md` in the style-guide section order, `docs/reference/OPERATORS.md`, a `CHANGELOG.md` `## [Unreleased]` entry | `docs/operators/functional/chunker_readme.md`, `OPERATORS.md`, `CHANGELOG.md` |

`CHANGELOG.md`: `AGENTS.md` says agents update it only when explicitly asked. This change asks for it explicitly
(tasks 1.9 and 2.6), so it adds `## [Unreleased]` entries.

Minimal validated flow: `sample_flows/advanced/structure_preservation.json` (`ingest_source` as the single root →
`extract_operator` with `additional_formats: ["json"]` and `heading_hierarchy: true` → `chunker` `hybrid`). Graph
flows turn `heading_hierarchy` on, because PDF headings are otherwise flat. It passes
`docling-pipelines --flow-file ... --validate` before it is run (task 5.2).

### Frontend architecture, properties panel, and run side panel

The frontend integration updates existing operator configuration panels and run side panel node summary components:

- **Extract properties panel (`Extract.tsx`):**
  - Parameter definitions updated in `frontend/public/parameterDefs/extract_operator_paramDef.json`.
  - In `frontend/src/components/PropertiesPanel/CustomPanels/Extract/Extract.tsx`, adds a Carbon `Toggle` for `heading_hierarchy` under provider configuration for both `docling_serve` (persisted as `provider_config.heading_hierarchy`, mapped to `do_pdf_heading_hierarchy`) and `docling_library` (persisted as `provider_config.heading_hierarchy`, mapped to PDF pipeline heading hierarchy options).
  - Reuses the existing Additional Formats checkboxes (`ADDITIONAL_FORMATS` in `Extract/constants.ts`, which already
    lists `json`). Today they render only inside the `docling_library` branch; they move above the provider branches so
    `docling_serve` shows them too. Both providers save the selection as `text_extraction.provider_config.additional_formats`,
    the key the backend adapter factory reads for every text provider. `json` produces the `content_json` column.
  - Updates values via `controller.updatePropertyValue({ name: ATTR.TEXT_EXTRACTION }, ...)`.
- **Chunker properties panel (`Chunker.tsx`):**
  - No new settings or UI toggles added. Chunker automatically processes `content_json` when present in input tables.
- **Run side panel Node Summary (`NodeSummary.tsx`):**
  - Formats `low_quality_docs` as at most one summary count line in the execution metadata table when present in extract operator node metadata.
- **Component hierarchy tree (Extract panel additions):**
  ```text
  ExtractPanelBody
  └── Accordion
      ├── AccordionItem (Text Extraction)
      │   ├── Dropdown (Text Provider: docling_serve, docling_library)
      │   ├── Checkbox group (Additional Formats: html, json, text, doctags, doclang; existing control, both providers)
      │   └── ProviderSpecificSection
      │       ├── [If docling_serve]
      │       │   ├── TextInput (Base URL)
      │       │   ├── VaultInput (API Key)
      │       │   └── Toggle (Heading Hierarchy, default: false)
      │       └── [If docling_library]
      │           ├── AccordionItem (Standard Pipeline)
      │           │   └── Toggle (Heading Hierarchy, default: false)
      │           └── ...
      └── ...
  ```

## Risks / Trade-offs

- [Bigger rows: `content_json`, boxes and table cells make rows larger] → Memmap already offloads large chunk lists,
  and `content_json` is opt-in through `additional_formats`.
- [Chunk text changes when a flow adds `content_json`] → It is Docling's chunker text of the JSON document instead
  of the document column's. Flows without `content_json` are unchanged, and task 5.4 evaluates the change before it
  is accepted.
- [Schema-1.11 compatibility against the pinned `docling` 2.150.1 / locked `docling-core` 2.108.0] → The `docling-core >= 2.107` minimum is already satisfied by `uv.lock`; task 1.12 verifies schema-1.11 loading with a regression check and preserves the current pins (regenerating `uv.lock` only if dependency declarations actually change).
- [Rich Office cells are flattened to text] → Accepted for now and listed for later. Office confidence is
  `unspecified`, which is not evidence of correctness, and it is stored as such.
- [An older docling-serve without `confidence` or `do_pdf_heading_hierarchy`] → The value is `null`, or the document
  fails when the setting is on. Both outcomes are visible, and neither is silent.

## Migration Plan

- No data migration. Flows without `content_json` produce exactly today's output. Flows with it get chunks cut from
  the JSON document plus the `structure` key, which downstream operators ignore.
- To opt in, add `additional_formats: ["json"]` to `extract_operator`, and optionally `heading_hierarchy: true`.
- Rollback: remove those settings, or revert the change. Stored vector-store rows never contain `structure` unless a
  feature mapping named it, so nothing needs cleaning up.

## Open Questions

1. **docling-serve 1.38.2 response shape.** Is `confidence` at the top level of the v1 async result, as on
   `ConvertDocumentResponse`, or per entry in `documents[]` on the presigned path? Does it include `pages`
   (expected, since 1.38.2 runs docling 2.151.1)? This was read historically from the 2.140/2.142.1 service model, not
   from a recorded 1.38.2 response, and has not yet been rechecked against the current locked `docling` 2.150.1. Task
   1.1 records a real response as a fixture first, and task 1.5 checks the confidence model on `docling` 2.150.1.
   Either answer fits the confidence design unchanged.
2. **Library heading hierarchy on the locked `docling` 2.150.1.** The option was verified historically on 2.130 only.
   Task 1.8 checks `heading_hierarchy_options.enabled` on the locked `docling` 2.150.1 standard PDF pipeline and the
   VLM pipeline (probably not applicable).
3. **Thread ids.** Do Docling JSON items carry the reading-order thread that DocLang shows as `thread`? Task 1.1
   checks; the answer decides only whether `elements[].thread_id` exists.
4. **Where the low-quality count is shown.** `low_quality_docs` is in the extract node's transform metadata and
   `low_quality_documents` in run metadata. Whether the node summary renders the count as one line as-is, or needs it
   added to a known metrics list, was not checked (task 1.11).
5. **Low-quality threshold.** Which grade or score separates broken input from usable input is open; Docling's
   `poor` misses a known broken document. Calibrated in evaluation, not here.
