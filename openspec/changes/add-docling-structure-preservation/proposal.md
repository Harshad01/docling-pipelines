# Proposal

## Why

Docling knows a lot about a document's structure: page boxes, table cells with row headers, row sections and merged
cells, key-value and form regions, list nesting, checkbox state and how confident it is about each page. Today almost
none of it reaches a chunk:

- `ChunkerOperator._docling_split_text()` builds a `DoclingDocument` from the document column (Markdown by default,
  DocLang when `doc_format: doclang`). It never reads the `content_json` column, even when `extract_operator`
  produced it through `additional_formats: ["json"]`.
- DocLang is lossy as a structure source: boxes are quantized to a 512x512 grid and named groups (key-value and form
  regions) are omitted by the default serializer. A DocLang round trip also changes items: inline formatting in DOCX
  becomes `inline` groups, PPTX paragraphs come back as `text`, and formulas come back as text inside new groups.
- `_build_chunk_dicts()` keeps only `chunk`, `chunk_sequence_number` and `start_index`; headings, labels, pages and
  cells are dropped.
- If DocLang deserialization fails, the chunker falls back to Markdown with one log line; nothing in the run shows
  that a document lost its structure.
- Docling's conversion confidence is never read. docling-serve returns it in the convert response, and the library
  returns it on `ConversionResult.confidence`.
- PDF heading levels are flat unless heading hierarchy inference is requested, and no setting requests it.

Knowledge-graph extraction (`add-kg-extract-operator`) needs this structure as code-readable data, so that
tables, regions, lists and checkboxes become facts by code, without asking an LLM to rediscover what Docling already
found.

## What Changes

- **`extract_operator`: fail clearly on bad requested JSON.** Upstream already writes the Docling JSON to
  `content_json` when `additional_formats` contains `json`; this change adds no new column or setting for it. The
  document column keeps the flow's `doc_format` (default `markdown`; graph flows use `doclang`). If JSON was requested
  but is missing, malformed or not a valid `DoclingDocument`, the document fails with a clear reason, so the next
  incremental run retries it. It is not silently processed without structure.
- **`extract_operator`: new `docling_confidence` column.** It holds Docling's conversion confidence (scores and
  grades) for the whole document, and per page when the provider reports it. Missing values are `null`, never `0`.
- **`extract_operator`: low-quality input count.** Documents whose Docling grade (`low_grade`)
  is `poor` are counted in one short line in the node summary (`low_quality_docs`). The per-document list is only
  in run metadata. There is no new column and no tuned threshold, and extraction still runs. A known broken document
  grades `fair`, not `poor`, so this count alone does not find it; a threshold is calibrated later in evaluation.
- **`extract_operator`: new opt-in `heading_hierarchy` setting** (boolean, default `false`) in both providers'
  `provider_config`. On `docling_serve` it sends `do_pdf_heading_hierarchy: true`. On `docling_library` it turns on
  the standard PDF pipeline's heading hierarchy option. When it is off, requests are the same as today.
- **`chunker`: chunks the Docling JSON document.** There is no new setting. When a row has `content_json`, the local
  Docling strategies (`hybrid`, plus `hierarchical` and `page` from `add-docling-chunker-upgrades`) load it with
  `DoclingDocument.model_validate_json` (the extract step stores it as a JSON string), and Docling's own chunker cuts
  that document. Structure is looked up from each chunk's `meta.doc_items` in the same document, so no
  item matching is needed. Chunk text is the plain text Docling's chunker produces; it is not DocLang markup. A `content_json` that
  cannot be loaded (legacy or external rows only) falls back to today's chunking without structure, counted and
  warned about. Without `content_json` the output is identical to today. Flow validation for KG flows without
  `content_json` belongs to the KG operators.
- **`chunker`: additive `structure` field on each chunk dictionary** (when `content_json` matches), with a fixed
  pyarrow type. It holds:
  - the heading path;
  - elements with their Docling ref, label and provenance (page, and a box in original page coordinates; boxes come
    only from JSON, never from DocLang's 512 grid);
  - tables, with each origin cell listed once with its span, row-header path, column-header path and row section;
  - key-value and form region ids and labels;
  - list nesting depth, ordinal, marker and lead-in;
  - checkbox state;
  - per-page size and per-page Docling confidence;
  - the chunk's page grade: the worst per-page `low_grade` of the pages it touches.
  Existing keys keep their names and meaning. With `content_json`, chunk text and boundaries come from the JSON
  document, so they can differ from chunks of the document column; without it they do not change.
- **`chunker`: hidden content is not chunked.** Docling's default content layer (body) is used; items on the
  `invisible` layer get no chunk text and no structure.
- **Dependency compatibility: `docling-core >= 2.107`.** Earlier `docling-core` 2.104 could not load the
  `DoclingDocument` schema 1.11 that docling-serve 1.38.2 produces ("Doc version 1.11.0 incompatible"). The current
  repository already pins `docling[rapidocr]==2.150.1` in `pyproject.toml` and locks `docling` 2.150.1 with
  `docling-core` 2.108.0 in `uv.lock`, so `docling-core >= 2.107` is kept as compatibility documentation and verified by
  a schema-1.11 regression check. `pyproject.toml` and `uv.lock` change together only if dependency declarations
  actually change.
- No LLM calls, no new Docling enrichments (picture description, code, formula, chart) and no Docling or
  docling-serve version change.
- **Frontend Extract panel and Node Summary:** `extract_operator` panel adds a `heading_hierarchy` toggle (saved as `provider_config.heading_hierarchy` for both providers) and shows the existing Additional Formats checkboxes, including `json`, for `docling_serve` as well as `docling_library`. The `chunker` panel introduces no new settings. The run side panel Node Summary displays at most one count line for low-quality documents (`low_quality_docs`).

## Non-goals

- Turning structure into facts or entities. That belongs to `add-kg-extract-operator`.
- Pairing keys with values inside a region, inferring table headers, or giving a row section a business meaning such
  as "total". This change only carries what Docling states.
- Structure for remote chunking (`chunker` with `provider: docling_serve`) or for the `simple` and `semantic`
  strategies. Their output does not change.
- Chunk identity or primary keys (`chunk_pk`), and any `vectordb` or `embeddings` change. The `structure` field is
  inert for them: embeddings keep building text from `chunk` (plus `summary` when present), and vector stores
  index only mapped features.
- Tuned thresholds or routing on confidence ("skip poor pages"). The only uses of confidence here are the
  low-quality count from Docling's own `poor` grade and the page grade carried on each chunk; calibration happens in
  evaluation later.
- Special picture-text handling, footnote and caption links, and formulas. These are left for later changes. A
  regression test checks that text inside pictures still reaches chunks.
- Office-specific normalization. Office files are tested (DOCX, PPTX, XLSX and HTML fixtures) but get no special
  handling here.
- Reordering multi-column text by geometry. Docling's reading order is kept; a thread id is carried only if the
  Docling JSON has one.
- Changing the pinned Docling or docling-serve versions. The reference server is docling-serve 1.38.2
  (docling 2.151.1). The repository pins `docling[rapidocr]==2.150.1` and locks `docling-core` 2.108.0, which are
  preserved without downgrade or upgrade.
- Redundant custom panels where existing panels suffice. The setting and format controls fit directly into the existing Extract properties panel and Node Summary.

## Capabilities

### New Capabilities
- `backend/chunker-operator`: chunks cut from the `content_json` document, the `structure` chunk field and its
  metadata contract.
  This capability is not yet in `openspec/specs/`. The active change `add-docling-chunker-upgrades` also introduces
  it, so the two changes add requirements to it under distinct names.

### Modified Capabilities
- `backend/extract-operator`: fails clearly on missing or invalid requested Docling JSON, adds the
  `docling_confidence` column, the low-quality input count and the `heading_hierarchy` setting.
- `frontend/properties-panel`: Adds `heading_hierarchy` toggle and `additional_formats` JSON selection to `extract_operator` panel; specifies passive configuration for `chunker`.
- `frontend/read-only-canvas/run-side-panel`: Displays at most one count line for `low_quality_docs` in `extract_operator` node summary.

## Impact

- **Layer**: Full-stack (Python backend and React frontend).
- **Backend**: `extract_operator` (`ExtractOperator`), `chunker` (`ChunkerOperator`). No REST route signatures, BFF routes, or Redux slices change.
  `GET /api/v1/operators/metadata` and flow validation show the new `heading_hierarchy` field automatically.
- **Frontend**: Adds `heading_hierarchy` toggle and `json` format selection in `frontend/src/components/PropertiesPanel/CustomPanels/Extract/Extract.tsx`, updates `frontend/public/parameterDefs/extract_operator_paramDef.json`, and formats `low_quality_docs` in `frontend/src/components/ReadOnlyCanvas/RunSidePanel/NodeSummary/NodeSummary.tsx`. Uses Carbon Design System components (`Toggle` and the existing Additional Formats `Checkbox` group, now shown for both providers) and tokens. No new BFF routes, `/ui` routes, Redux slices, or SCSS modules required.
- **Operators**: `extract_operator` (`ExtractOperator`), `chunker` (`ChunkerOperator`).
- **Code**:
  - `core/operators/extract/adapters/outbound/text_extraction/docling_serve_adapter.py`, `docling_adapter.py`,
    `docling_serve_config.py`, `docling_library_config.py`
  - `core/operators/operator_utils.py` (`extract_content`)
  - `core/operators/extract/ports/outbound/text_extraction.py` (`TextExtractionPort` result accumulator and column
    assembly, the non-streaming path)
  - `core/operators/extract/extract_operator.py` (combined text+entity streaming assembly)
  - `core/operators/functional/chunker.py`, plus one new module for structure building next to it
  - `core/constants/operator_constants.py`
  - Dependency lock: `pyproject.toml` and `uv.lock` keep `docling[rapidocr]==2.150.1` and `docling-core` 2.108.0
    (`>= 2.107` compatibility floor verified by regression check; `uv.lock` is regenerated only if dependency
    declarations actually change)
- **Storage adapters**: none.
- **Docs**: `docs/reference/OPERATORS.md`, `docs/operators/functional/chunker_readme.md`,
  `docs/operators/extract/extract_operator_readme.md`, `CHANGELOG.md` (`## [Unreleased]`), and the sample flow `sample_flows/advanced/structure_preservation.json` (with `heading_hierarchy: true`).
- **Acceptance**: the change is evaluated against the project's evaluation set before and after, and is accepted
  only if it does not reduce quality; see task 4.4.
- **Depends on**: `add-docling-chunker-upgrades` (active upstream change). It keeps the chunk schema; this change
  extends it. See design.md, "Composition with add-docling-chunker-upgrades".
