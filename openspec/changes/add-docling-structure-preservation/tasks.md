# Tasks

Every task is sized at **2 hours or less**; its estimate is in brackets after the tag. A task that runs over is split
before it continues. Unit tests use recorded fixtures only: no live docling-serve, no model calls. Fixtures are
recorded once from docling-serve 1.38.2 (task 1.1) and checked in under `tests/fixtures/docling_structure/`.

## 1. Extract operator

- [ ] 1.1 [backend] [2 h] Record fixtures from docling-serve 1.38.2: one invoice PDF (key-value regions,
  checkbox), one table PDF with merged cells, row headers and a row section, one numbered-list contract page, one bill
  PDF whose text sits inside pictures, and the Office files: a DOCX with italic runs, nested lists and checkboxes, a
  PPTX with a merged-cell table, an XLSX with a table on the `invisible` layer, and one HTML page. For each, save the
  v1 async result JSON (with `confidence`) and the `json` and `doclang` artifacts. Write down where `confidence` sits
  in the response, whether it has `pages` (design open question 1), and whether JSON items carry a reading-order
  thread id (open question 3). Verify: fixture files load in a test (after task 1.12).
- [ ] 1.2 [backend] [1.5 h] Keep today's `content_json` output (no new column or setting) and fail the document
  when requested JSON is missing or unfetchable (v1 and v2 in `docling_serve_adapter.py`). Tests: JSON requested on both providers; not
  requested (no column, request unchanged); missing JSON and unfetchable JSON artifact (document in `failed_docs`
  with a reason, other documents processed).
- [ ] 1.3 [backend] [1.5 h] Validate requested JSON in the adapters (design: "A missing or invalid requested JSON fails the document"): empty, malformed, or not a valid
  `DoclingDocument` fails the document with the reason, on serve (replace the raw-text-on-decode-error path for JSON)
  and library (replace export error → `None` for JSON). Tests: malformed artifact, incompatible schema with the
  validation error in the reason, library export error, `.txt` with JSON requested still succeeds, other secondary
  formats keep today's behaviour.
- [ ] 1.4 [backend] [1 h] Retry test for 1.2 and 1.3: a document that failed only because of missing or invalid JSON
  is extracted again on a second run over unchanged input (incremental metadata). Verify: the test passes.
- [ ] 1.5 [backend] [1.5 h] Map confidence in the adapters: library from the Docling confidence report in
  `operator_utils.extract_content`; serve from the response `confidence`, including `pages` (string keys to `int32`
  `page_no`), verifying the response and library confidence models against the locked `docling` 2.150.1 (design open
  question 1). Define the explicit `docling_confidence` struct type once. Tests on the adapter result: library
  per-page, serve per-page (from the 1.1 fixture), serve without `pages` (older server), NaN to `null`, `unspecified`
  kept, `.txt` gives `null`.
- [ ] 1.6 [backend] [1.5 h] Carry `docling_confidence` through the non-streaming path: `TextExtractionPort`'s
  per-result accumulator and `_apply_extracted_content` (failed positions removed like format lists; column always
  added with the explicit type). Tests: row alignment after a failed middle document, all-`null` batch keeps the
  type, two batches (one with reports, one without) concatenate.
- [ ] 1.7 [backend] [1.5 h] Carry `docling_confidence` through `ExtractOperator`'s combined text+entity streaming
  assembly, the same way as 1.6. Tests: the same three cases in streaming mode, plus equal column type and values for
  the same documents in both modes.
- [ ] 1.8 [backend] [1.5 h] Add `heading_hierarchy: bool = False` to `DoclingServeConfig` and
  `DoclingLibraryConfig`, and to `ExtractOperator.get_metadata()` `ATTRIBUTES` (bool, optional, default `false`,
  same default as the config models) with a type check in `validate()`. Send `do_pdf_heading_hierarchy` only when
  true. On the library path, enable the standard PDF pipeline's heading hierarchy option, and verify the option name
  and behavior on the locked `docling` 2.150.1 (open question 2). Tests: default request unchanged (assert the exact options dict), enabled on both providers,
  a separate serve mapping test (config `provider_config.heading_hierarchy: true`, as the panel saves it, gives
  `do_pdf_heading_hierarchy: true` in the outgoing request options and no `heading_hierarchy` key there),
  non-boolean rejected by validation, server rejection gives a failed document with no retry.
- [ ] 1.9 [backend] [1 h] Document the extract side in `docs/operators/extract/extract_operator_readme.md` and the
  extract section of `docs/reference/OPERATORS.md`: `content_json` as the structure source (existing
  `additional_formats: ["json"]`), the missing/invalid-JSON failure rule, the `docling_confidence` column (null
  rules; per-page needs docling-serve on docling 2.140 or later), the `low_quality_docs` count and
  `low_quality_documents` list, and `heading_hierarchy`. Follow the section order in
  `docs/guides/DOCUMENTATION_STYLE_GUIDE.md`. Add a `CHANGELOG.md` `## [Unreleased]` entry for the extract side. Verify that every documented key matches the config
  schema shown by `docling-pipelines --list-operators --verbose`.
- [ ] 1.10 [backend] [1.5 h] Operator contract for `extract_operator` (design "Operator contract"): declare
  `docling_confidence` (struct) in `get_metadata()` `FEATURES` (`AVAILABLE_FOR_VECTOR_DB: False`, not mandatory),
  and no other new column; keyword-only parameters and logging rules (`%s`, no f-strings, ASCII, `extra=self.common_log_arguments`, no
  document content) on all new code. Tests from the skill list, parametrized: exact output schema and values with JSON
  and confidence; zero-row input unchanged; invalid `heading_hierarchy`; null and missing confidence; a simulated
  docling-serve failure; processed/failed counts including JSON failures; the new feature is listed in metadata and
  default feature mappings do not include it.
- [ ] 1.11 [backend] [1 h] Low-quality input count (design: "Low-quality input count"): in both assembly paths, count
  documents with `docling_confidence.low_grade == "poor"` in `low_quality_docs` and list them (`doc_id`, `doc_name`,
  `low_grade`) in `low_quality_documents` in run metadata. No column. Check how the node summary shows metadata
  and make the count one short line there (open question 4). Document the known limit (a broken document grading
  `fair` is not counted; calibration is in evaluation). Tests: poor is counted and listed; other grades,
  `unspecified` and missing are not; the document is still extracted; no new column; `node_status`
  unchanged; the summary has one count line.
- [ ] 1.12 [backend] [1 h] Verify Docling schema-1.11 compatibility against the preserved dependency pins
  (`docling[rapidocr]==2.150.1` in `pyproject.toml`; locked `docling` 2.150.1 and `docling-core` 2.108.0 in `uv.lock`,
  satisfying the `docling-core >= 2.107` compatibility floor). Do not downgrade `docling` and regenerate `uv.lock` only
  if dependency declarations actually change (if they do, run `uv lock` and `uv pip install -e ".[dev]"` and commit both
  files together). Test: schema-1.11 regression check confirming the docling-serve 1.38.2 JSON fixture loads with
  `DoclingDocument.model_validate_json` under locked `docling-core` 2.108.0.

## 2. Chunker structure

- [ ] 2.1 [backend] [2 h] Chunk the `content_json` document in `chunker.py` (design "Chunk the `content_json`
  document"): load it with `DoclingDocument.model_validate_json`, cut it with the configured Docling chunker and
  settings, and keep today's path when `content_json` is absent. Add `CHUNK_STRUCTURE_TYPE`, `structure_docs`,
  `structure_unparsed_docs` and the single per-transform-call WARNING. Build inline output with the explicit type
  in `_finalize_table` whenever the input table has a `content_json` column (whatever its values), and today's type
  when it has none. Tests: chunks equal `HybridChunker` output for the JSON document and contain
  no DocLang tags; unloadable external JSON falls back to today's chunks with `structure = null`, is counted and not
  failed; a `content_json` column with only `null` values gives the explicit type with `structure = null` on every
  chunk; no `content_json` column gives today's exact output and no warning; simple/semantic/remote unchanged; node status
  unchanged.
- [ ] 2.2 [backend] [2 h] Create `functional/chunk_structure.py`, a pure module of static functions from the
  `content_json` `DoclingDocument` + `DocChunk` to a dict. The chunker calls it inside the chunk loop of
  `_docling_split_text`, while the `DocChunk` still exists, and carries the dict in the chunk's metadata. It fills headings, elements (ref, label, provenance) and
  pages (size), all looked up from the chunk's `meta.doc_items` in that document. Tests against the fixtures:
  original boxes and page sizes from JSON while the document column is DocLang (no 512-grid values), refs resolve in
  `content_json`, heading path with hierarchy enabled, `page` chunks have empty headings.
- [ ] 2.3 [backend] [2 h] Add tables to `chunk_structure.py`: origin cells from `table_cells`, spans, header flags,
  `column_header_path`, `row_header_path`, `section`, the first-chunk-only rule and the `document_index` exclusion.
  Tests: merged cell once, two-row column header with row header, row section, headerless table that still has a
  row section, a table split over three chunks, a table of contents.
- [ ] 2.4 [backend] [2 h] Add regions, lists and checkboxes to `chunk_structure.py`: `region_ref` and `regions`,
  `list_info` (depth, ordinal, marker, enumerated, lead-in), `checked`, all from the ancestors of each chunk's
  `meta.doc_items` in the JSON document.
  Tests: key-value region, element outside any region, nested numbered list with lead-in, list without lead-in, both
  checkbox states.
- [ ] 2.5 [backend] [1 h] Join `docling_confidence.pages` onto `structure.pages` by `page_no`, and set
  `structure.low_grade` to the worst page grade (design "Confidence"). Tests: per-page join, chunk grade `poor` over
  `poor` + `good` pages, `unspecified` ignored, document-only confidence gives `null` page values and `null` chunk
  grade, poor page still chunked, missing column gives `null` values.
- [ ] 2.6 [backend] [1 h] Document the chunker side in `docs/operators/functional/chunker_readme.md` and the chunker
  section of `docs/reference/OPERATORS.md`: the chunk source rule (chunks cut from `content_json`; chunk text is
  Docling's plain chunk text, not DocLang), the `structure` field table with the origin-cell definition and
  `low_grade`, hidden content not chunked, `structure_docs` / `structure_unparsed_docs` (per transform call) and the
  unloadable-JSON warning. Follow the style
  guide. Add a `CHANGELOG.md` `## [Unreleased]` entry for the chunker side. Verify that the example output in the
  readme matches a fixture run from task 2.2.
- [ ] 2.7 [backend] [1.5 h] Operator contract for `chunker`: declare `structure` in `get_metadata()` `FEATURES` as a
  chunk-level struct feature (`AVAILABLE_FOR_VECTOR_DB: False`, not mandatory); `get_required_features()` stays
  `content`; keyword-only `@staticmethod` functions in `chunk_structure.py`; logging rules on all new code. Tests
  from the skill list, parametrized: exact `chunked_content` schema with `structure`; zero-row input unchanged and
  free of type-inference errors; missing `content_json` / `docling_confidence` columns and null values; a simulated
  chunker failure still recorded through `record_failed_document`; processed/failed counts and
  `structure_docs` / `structure_unparsed_docs`; default feature mappings do not include `structure`.
- [ ] 2.8 [backend] [1 h] Hidden content (design "Content layers"): confirm Docling's chunkers use the body layer
  only on the locked `docling-core` 2.108.0. Test with the XLSX fixture: the `invisible` table's cell text is in no chunk and
  no `structure` entry refers to it; the visible tables have entries.
- [ ] 2.9 [backend] [1 h] Picture-text regression test: the bill fixture whose text sits inside pictures, extracted
  through `docling_serve` with JSON and chunked, has chunk text containing that picture text, and its chunks carry
  `structure`.
- [ ] 2.10 [backend] [0.5 h] Thread id (design "Reading order and thread ids"): if task 1.1 found a thread id on JSON
  items, add nullable `elements[].thread_id` to `CHUNK_STRUCTURE_TYPE` with a test on an interleaved two-column
  signature page; if not, record that in the chunker readme and add no field.

## 3. Compatibility and composition

- [ ] 3.1 [backend] [1.5 h] Storage tests: stable `chunked_content` type across documents with and without tables,
  concatenation across two batches, a micro-batch whose `content_json` values are all `null` or unloadable (all
  `structure = null`) combined with a structured batch through the same combine step micro-batching uses (equal
  types, all rows kept), and the memmap file holds `structure` equal to inline output.
- [ ] 3.2 [backend] [1.5 h] Downstream tests: `embeddings` input text unchanged with summarization off and on
  (`summary` prefix kept, `structure` ignored); `vectordb` prepared documents (OpenSearch, Milvus) identical with and
  without `structure` under default feature mappings.
- [ ] 3.3 [backend] [1.5 h] Composition with `add-docling-chunker-upgrades`. If that change is merged: `structure`
  is produced for `hierarchical` and `page`, and `contextualize: true` changes `chunk` but not `structure`. If it is
  not merged, mark these tests skipped with a reason that points to that change.
- [ ] 3.4 [backend] [1.5 h] Structure on every fixture format: PDF, DOCX, PPTX, XLSX and HTML fixtures with
  `content_json` all count in `structure_docs` (none in `structure_unparsed_docs`). DOCX has nested `list_info` and
  both checkbox states, PPTX has a table with spans, XLSX gets no special handling beyond hidden content and keeps
  `unspecified` grades. Rows without `content_json` give the same chunks as before this change.
- [ ] 3.5 [backend] [1 h] Pin one shared structure-to-text fixture for the consumers `add-kg-extract-operator` and
  `add-graph-store-operator`: one chunked document whose table payload sits on the first chunk while later chunks hold
  the row text. Include the row's DocLang document column, `content_json` and `structure.low_grade`, so consumers
  can resolve refs and read the page grade.
  Check the field names and `int32` types it uses against those changes' designs. Verify: the fixture loads with
  the explicit struct type.

## 4. Frontend UI, Extract properties panel, and run side panel

- [ ] 4.1 [frontend] [1 h] Update parameter definition in `frontend/public/parameterDefs/extract_operator_paramDef.json` to include `heading_hierarchy` boolean attribute under `provider_config` for both `docling_serve` and `docling_library` providers.
- [ ] 4.2 [frontend] [1.5 h] Update Extract panel in `frontend/src/components/PropertiesPanel/CustomPanels/Extract/Extract.tsx`: add the
  `heading_hierarchy` Toggle under the `docling_serve` and `docling_library` sections, saved as
  `provider_config.heading_hierarchy` for both (never `do_pdf_heading_hierarchy`). Move the existing Additional
  Formats checkboxes (`ADDITIONAL_FORMATS`, which already lists `json`) out of the `docling_library` branch so they
  render for both providers, and save the selection as `provider_config.additional_formats` for `docling_serve` too.
  Add no new format control.
- [ ] 4.3 [frontend] [1 h] Update NodeSummary in `frontend/src/components/ReadOnlyCanvas/RunSidePanel/NodeSummary/NodeSummary.tsx` to format and render `low_quality_docs` as a single summary count line for `extract_operator` execution.
- [ ] 4.4 [frontend] [1 h] Add frontend unit tests in `frontend/src/components/PropertiesPanel/CustomPanels/Extract/__tests__/`:
  `heading_hierarchy` toggle saves `provider_config.heading_hierarchy` on both providers and no
  `do_pdf_heading_hierarchy` key; checking `json` on `docling_serve` saves `provider_config.additional_formats`
  with `"json"` and shows it checked when reopened; unchecking removes only `json`; the same on `docling_library`;
  and `NodeSummary` rendering. Run `npm run lint` and verify TypeScript compilation.

## 5. Integration validation

- [ ] 5.1 [both] [1 h] Run `uv run pytest tests/unit/operators/chunker/ tests/unit/operators/extract/ -v`,
  `uv run ruff check --fix .`, `uv run ruff format --check .`, `uv run mypy .` and `uv build`, with zero new errors
  and a built package. Run `docling-pipelines --list-operators --verbose` and confirm both operators' `short_name`,
  owner `docpipe`, category, availability, the `heading_hierarchy` attribute and the `docling_confidence` /
  `structure` features. Confirm both stay in `DOCPIPE_OPERATORS` (registry test).
- [ ] 5.2 [backend] [1.5 h] Add the minimal flow `sample_flows/advanced/structure_preservation.json`
  (`ingest_source` as the single root → `extract_operator` (docling_serve 1.38.2, doc_format: doclang,
  additional_formats: ["json"], heading_hierarchy: true) → `chunker` (hybrid)). Pass `docling-pipelines --flow-file
  sample_flows/advanced/structure_preservation.json --validate`, then run it on the fixture documents. Check
  `structure_docs` equals the fixture count, `structure_unparsed_docs == 0`, non-empty `tables` / `regions` /
  `list_info` where the fixture has them, heading paths deeper than one level on the contract page, and the
  `docling_confidence` column.
- [ ] 5.3 [both] [0.5 h] Run `openspec validate add-docling-structure-preservation --strict` and fix any findings.
- [ ] 5.4 [backend] [2 h] Quality gate. Evaluate the flow against the project's evaluation set before and after this
  change (graph numbers and answers); this change does not build an evaluation engine. The change is accepted only if
  it does not reduce quality; intended behaviour changes (chunks cut from the JSON document) are listed in the
  comparison. Include the known broken document that grades `fair`, and record which grade or score would have
  flagged it; no threshold is set in this change. If the before results are not available, the task stays open and
  the change is not accepted.

## Workflow follow-up

- Archive `add-docling-chunker-upgrades` first, then archive this change with
  `openspec archive add-docling-structure-preservation` once the tasks above are done (including the quality gate 5.4).
