# ChunkerOperator

Splits document text into overlapping chunks for embedding generation and vector storage.

- **Short Name:** `chunker`
- **Category:** Functional

---

## Overview

`ChunkerOperator` breaks extracted document text into smaller, contextually coherent pieces
(chunks) that fit within embedding model token limits. It supports three strategies — simple
fixed-size, semantic content-aware, and hybrid Docling-based — and can optionally summarise
each chunk using an LLM.

Chunking can run locally (default) or be offloaded to a remote `docling-serve` instance for
distributed workloads.

---

## Key Features

- Three chunking strategies: `simple`, `semantic`, `hybrid`
- Optional LLM-based chunk summarisation (LiteLLM or WatsonX)
- Remote chunking via `docling-serve` API
- Configurable chunk size and overlap
- Optionally retains the original content column alongside chunks
- Outputs `chunk_sequence_number` and `start_index` for precise retrieval
- Local `hybrid` chunking cuts the Docling JSON document when a row has `content_json`, and gives each chunk a `structure` value: page boxes, tables, form regions, lists, checkbox state and page grades

---

## Operator Configuration

```json
{
  "type": "chunker",
  "name": "chunk_documents",
  "config": {
    "chunk_type": "hybrid",
    "chunk_size": 512,
    "chunk_overlap": 128,
    "provider": "docling_library",
    "doc_column": "content",
    "retain_original_content": false
  },
  "depends_on": ["extract_documents"]
}
```

---

## Parameters

### Common parameters

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `chunk_type` | string | No | `"simple"` | Chunking strategy: `simple`, `semantic`, or `hybrid` |
| `chunk_size` | integer | No | `2048` | Max chunk size — characters for `simple`, tokens for `hybrid`; ignored by `semantic` |
| `chunk_overlap` | integer | No | `200` | Overlap between consecutive chunks (characters or tokens). Max `512`. |
| `chunk_overlap_percentage` | integer | No | `20` | Overlap expressed as a percentage of `chunk_size` (0–40). Validated for `simple` and `hybrid` only. Values above 20 produce a warning. |
| `doc_column` | string | No | `"content"` | Input column containing text to chunk |
| `retain_original_content` | boolean | No | `false` | Keep the original content column in the output table |
| `docling_tokenizer` | string | No | `"sentence-transformers/all-MiniLM-L6-v2"` | HuggingFace tokenizer for `hybrid` chunking only |
| `contextualize` | boolean | No | `false` | Add the headings and captions of a chunk to its text, for `hybrid` chunking only. Use it when names appear only in headings, for example the seller of an invoice. Set it to `true` to keep the headings that `docling_serve` chunks always had in earlier versions |

### Semantic chunking parameters

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `semantic_embeddings_model` | string | Yes (semantic) | — | Ollama model for semantic boundary detection (e.g. `nomic-embed-text`) |
| `breakpoint_threshold_type` | string | No | `"percentile"` | Split heuristic: `percentile`, `standard_deviation`, `interquartile`, `gradient` |
| `breakpoint_threshold_amount` | float | No | null | Threshold value for the chosen heuristic (e.g. `95.0` for percentile) |

### Remote (docling-serve) chunking parameters

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `provider` | string | No | null | `"docling_library"` (local) or `"docling_serve"` (remote) |
| `provider_config.api_base` | string | Yes (remote) | — | Base URL of docling-serve instance |
| `provider_config.api_key` | string | No | — | API key for docling-serve |
| `provider_config.timeout` | integer | No | `300` | Request timeout in seconds |
| `provider_config.poll_interval` | integer | No | `2` | Polling interval for async requests |
| `provider_config.max_retries` | integer | No | `3` | Maximum retry attempts |
| `provider_config.verify_ssl` | boolean | No | `true` | Set `false` for self-signed certificates |

### Summarisation parameters (`summarization` object)

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `summarization.provider` | string | No | `"litellm"` | LLM provider: `litellm` or `watsonx` |
| `summarization.provider_config` | object | Yes (if summarization) | — | Provider-specific config including `model_id` |
| `summarization.summary_sentences` | integer | No | `2` | Target sentences per summary (1–5) |
| `summarization.summary_max_words` | integer | No | `20` | Max words per summary (10–100) |
| `summarization.max_input_tokens` | integer | No | `8000` | Max tokens per LLM request (1000–32000) |

---

## Output Columns

All original columns (except `content` when `retain_original_content: false`) are preserved.

| Column | PyArrow Type | Description |
|---|---|---|
| `chunked_content` | `list<struct<chunk: string, start_index: int64, summary: string?>>` | Array of chunk objects |
| `chunk_sequence_number` | `int64` | Sequential chunk index within the source document |
| `start_index` | `int64` | Token/character position of the chunk in the source document |

Each item in `chunked_content`:
- `chunk` — text content of the chunk
- `start_index` — position in the original text
- `summary` — present only when summarisation is enabled
- `structure` — present only when the input has a `content_json` column and the strategy is local `hybrid` (see below)

### Structure from `content_json`

The chunk source depends on the row:

- **Row has a loadable `content_json`** (the Docling JSON that `extract_operator` writes with `additional_formats: ["json"]`): the local `HybridChunker` cuts that document with the same settings as before. `chunk` is the plain text Docling produces for the chunk, not DocLang markup. Each chunk gets a `structure`. The chunker adds no setting for this.
- **Row has no `content_json` value**: the chunker cuts the document column exactly as before, and `structure` is `null`.
- **Row has a `content_json` that cannot be loaded as a `DoclingDocument`** (a legacy table, an empty string or a producer other than `extract_operator`): the row is chunked from the document column as before, `structure` is `null`, and the row is counted in `structure_unparsed_docs`. It is not recorded as failed.

The `simple` and `semantic` strategies and the `docling_serve` provider never read `content_json` and add no `structure` key. When the input has no `content_json` column, `chunked_content` has exactly the type it had before. When it has the column, `chunked_content` has one fixed type in every batch, even when no row of a batch has loadable JSON, so batches combine. Zero-row and all-failed batches that have `content_json` emit an empty `chunked_content` column with that same fixed type. A row whose document column is blank is chunked when its JSON loads, and fails when it does not.

`content_json` makes the input table larger. The chunker measures the input table against the memmap threshold (100 MB by default), so batches near the threshold can store `chunked_content` inline in one batch and as memmap file references in the next.

On the `docling_library` provider, `heading_hierarchy` on the extract operator also applies to image inputs, so their JSON carries heading levels as well.

Items on Docling's `invisible` content layer (for example a hidden spreadsheet table) appear in neither the chunk text nor `structure`.

`structure` fields:

| Field | Type | Description |
|---|---|---|
| `headings` | `list<string>` | Heading path of the chunk, outermost first. Empty when the document has no headings. Heading levels in PDFs need `heading_hierarchy: true` on the extract operator |
| `low_grade` | `string` | Worst `low_grade` among the chunk's `pages` (`poor` < `fair` < `good` < `excellent`); `unspecified` and missing grades are ignored; `null` when no page is graded |
| `elements` | `list<struct>` | The chunk's Docling items in reading order: `ref` (a `self_ref` in `content_json`), `label`, `provenance` (page and box exactly as in the JSON, with `coord_origin`), `region_ref`, `list_info`, `checked` |
| `regions` | `list<struct>` | Each `key_value_area` or `form_area` group that holds an element of the chunk: `ref`, `label`, `name`. Keys are not paired with values |
| `tables` | `list<struct>` | Each table (label `table`) once per document, on the first chunk that holds it: `ref`, `label`, `caption`, `num_rows`, `num_cols`, `cells`. Later chunks list the table's `ref` in `elements` only. A table of contents (`document_index`) has no entry |
| `pages` | `list<struct>` | Each page the elements touch: `page_no`, `width`, `height` from the JSON, and `mean_grade`, `low_grade`, `mean_score`, `low_score` from `docling_confidence.pages` for that page (`null` without a per-page entry; the document grade is never used) |

An **origin cell** is one cell as Docling detected it, so a merged cell is one entry that covers several grid positions. `cells` lists origin cells only, with `text`, `start_row`, `end_row`, `start_col`, `end_col` (end exclusive), `column_header`, `row_header`, `row_section`, `column_header_path` (texts of the column-header cells above the cell whose columns overlap it, top to bottom), `row_header_path` (texts of the row-header cells to its left whose rows overlap it, left to right) and `section` (text of the nearest row-section cell starting at or above the cell's first row). Headers Docling did not flag are not inferred. Do not expand a merged cell over its grid positions: a value would count several times.

In `list_info`, `depth` is 1 for a top-level list, `ordinal` is the 1-based position in the list, and `lead_in_ref` / `lead_in_text` come from the closest visible body text item directly before the list among its parent's children (headings and titles are excluded; headings are in `structure.headings`, and items on the hidden layer are skipped). `checked` is `true` for `checkbox_selected`, `false` for `checkbox_unselected` and `null` for every other element.

Docling's JSON items carry no thread id on the docling-serve version this change was recorded against (1.38.2), so `elements` has no `thread_id`.

Example `structure` of the chunk `- [x] Paid\n- [ ] Overdue` from the recorded `invoice.pdf` result:

```json
{
  "headings": ["INVOICE", "Line items", "Payment status"],
  "low_grade": "good",
  "elements": [
    {
      "ref": "#/texts/9",
      "label": "checkbox_selected",
      "provenance": [
        {
          "page_no": 1,
          "l": 58.63142776489258,
          "t": 453.3625183105469,
          "r": 102.01100000000001,
          "b": 439.10791015625,
          "coord_origin": "BOTTOMLEFT"
        }
      ],
      "region_ref": "#/groups/1",
      "list_info": null,
      "checked": true
    },
    {
      "ref": "#/texts/10",
      "label": "checkbox_unselected",
      "provenance": [
        {
          "page_no": 1,
          "l": 159.0215606689453,
          "t": 453.0877380371094,
          "r": 222.18500000000006,
          "b": 439.1445617675781,
          "coord_origin": "BOTTOMLEFT"
        }
      ],
      "region_ref": "#/groups/1",
      "list_info": null,
      "checked": false
    }
  ],
  "regions": [{"ref": "#/groups/1", "label": "form_area", "name": "group"}],
  "tables": [],
  "pages": [
    {
      "page_no": 1,
      "width": 595.0,
      "height": 842.0,
      "mean_grade": "excellent",
      "low_grade": "good",
      "mean_score": 0.9123407639563084,
      "low_score": 0.8334474515169858
    }
  ]
}
```

Transform metadata, only when at least one row of the call has `content_json`: `structure_docs` (documents chunked from their JSON) and `structure_unparsed_docs` (documents whose JSON could not be loaded). Both are per transform call; a run's totals are the sums over its calls. When `structure_unparsed_docs` is greater than 0 the chunker logs one WARNING for the call naming the count. `node_status` does not change.

Memory-mapped chunk storage holds the same `structure` as inline output. The `embeddings` operator builds its text from `chunk` (prefixed by `summary`), and `vectordb` indexes only mapped features, so `structure` changes neither unless a feature mapping names it. It is declared as a feature with `AVAILABLE_FOR_VECTOR_DB: False`.

---

## Examples

### Example 1 — Simple chunking

```json
{
  "type": "chunker",
  "name": "simple_chunker",
  "config": {
    "chunk_type": "simple",
    "chunk_size": 1000,
    "chunk_overlap": 200,
    "doc_column": "content"
  },
  "depends_on": ["extract"]
}
```

### Example 2 — Semantic chunking

```json
{
  "type": "chunker",
  "name": "semantic_chunker",
  "config": {
    "chunk_type": "semantic",
    "semantic_embeddings_model": "nomic-embed-text",
    "breakpoint_threshold_type": "percentile",
    "breakpoint_threshold_amount": 95.0,
    "doc_column": "content"
  },
  "depends_on": ["extract"]
}
```

### Example 3 — Hybrid chunking with summarisation

```json
{
  "type": "chunker",
  "name": "hybrid_chunker",
  "config": {
    "chunk_type": "hybrid",
    "provider": "docling_library",
    "chunk_size": 512,
    "chunk_overlap": 50,
    "docling_tokenizer": "sentence-transformers/all-MiniLM-L6-v2",
    "summarization": {
      "provider": "litellm",
      "provider_config": {
        "model_id": "llama3.2",
        "api_base": "http://localhost:11434/v1",
        "api_key": "<ollama>"
      },
      "summary_sentences": 2,
      "summary_max_words": 30
    }
  },
  "depends_on": ["extract"]
}
```

### Example 4 — Remote chunking via docling-serve

```json
{
  "type": "chunker",
  "name": "remote_chunker",
  "config": {
    "chunk_type": "hybrid",
    "chunk_size": 512,
    "chunk_overlap": 128,
    "provider": "docling_serve",
    "provider_config": {
      "api_base": "https://docling-serve.example.com",
      "timeout": 120,
      "max_retries": 3
    }
  },
  "depends_on": ["extract"]
}
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Connection to docling-serve timed out` | Remote service unreachable | Verify `api_base` is correct and the service is running; increase `timeout` |
| `Docling-serve returned no chunks` | Empty or non-markdown input | Verify the `doc_column` column contains non-empty markdown text |
| SSL verification errors | Self-signed certificate on docling-serve | Set `provider_config.verify_ssl: false` for testing; use a valid cert in production |
| Semantic chunking hangs | Ollama not running | Start Ollama: `ollama serve && ollama pull <model>` |
| Very large number of tiny chunks | `chunk_size` is too small | Increase `chunk_size`; recommend 512–1024 tokens for hybrid |
| Chunks have `structure` = `null` and `structure_unparsed_docs` is above 0 | `content_json` cannot be loaded as a `DoclingDocument`, for example JSON from an older or newer Docling schema | Re-extract with `additional_formats: ["json"]` on a docling-serve that matches the installed `docling-core` |
| Chunk text differs from earlier runs of the same flow | The flow now passes `content_json`, so chunks are cut from the Docling JSON instead of the document column | Remove `json` from the extract `additional_formats` to chunk the document column as before |
| `docling_serve` chunks no longer contain headings | Headings are now added only on request, as for local chunks | Set `contextualize: true` |
| Downstream embeddings fail | Input column name mismatch | Ensure the `doc_column` matches what `ExtractOperator` writes (default: `content`) |

---

## Architecture

### Strategy selection guide

| Strategy | Best for | Dependencies |
|---|---|---|
| `simple` | Quick prototyping, plain text | None |
| `semantic` | Narrative text where sentence boundaries matter | Ollama |
| `hybrid` | Structured documents (PDFs with sections, tables) | Docling library or docling-serve |

### Chunk size guidance

- **512–1024 tokens**: Better for precise retrieval
- **1024–2048 tokens**: Better for preserving context
- **Overlap**: Recommend 10–25% of chunk size (e.g. 128 for 512)

### Typical pipeline position

```
Ingest → Extract → Chunker → Embeddings → VectorDB
```

### Sample flow

See [`sample_flows/use_cases/invoice_processing.json`](../../../sample_flows/use_cases/invoice_processing.json).
