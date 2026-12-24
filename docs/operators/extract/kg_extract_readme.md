# KGExtractOperator

Extracts source-backed entities, facts and document-scoped aliases from the chunks of each document, and adds them to the table as typed columns. Short name: `kg_extract` · Category: Extract

## Overview

`KGExtractOperator` reads the `chunked_content` column of the chunker and the Docling JSON of each row (`content_json`),
and returns the same table with five added `kg_*` columns. It reads and writes no graph and keeps nothing between runs,
so a document that failed is simply extracted again the next time it arrives. The
[graph_store](../storage/graph_store_readme.md) operator stores the columns.

Facts come from two kinds of source, and every proposal from every source goes through the same checks:

- **Structure.** Where a chunk carries native Docling structure, code reads table rows, label/value tables and
  checkboxes directly. A row is quoted as one contiguous span of the chunk text. A row whose cells fit more than one
  span, or whose span would run through a cell of another row, is not emitted and is counted in `ambiguous_table_rows`.
  Repeated rows need one unambiguous span per origin. Cell fallback withholds values shared by unresolved rows.
- **Model.** The configured model reads the chunk text. Open extraction is the default. When the upstream classifier
  supplies a `document_type` with a class schema that lists fields, those fields guide the model and the facts carry
  `schema_llm` instead of `open_llm` as their source.

Checks run in code, with no further model call:

- **Quotes.** A quote must occur in the chunk that produced it, ignoring only differences in white space. Context shown
  to the model is never quotable.
- **Numbers and dates.** Every number and date a fact asserts must occur, by value, in each of its quotes. This is a
  check that a value is present. It does not judge whether a quote entails a fact. Month names are read in English
  only. Recognized unsupported month forms such as `6 juin 2024` and `août 2024` are flagged `value_uncheckable`.
  A currency or a known unit needs the same one beside a matching amount in the quote.
- **Roles.** Each participant of a fact must be named in the quote, directly or through a proved alias. The first
  participant must also be the first one the quote names. A participant that is a description and no specific thing,
  such as a product text, stays in the fact as words without an entity link.
- **Short quotes.** Models often quote `Qty = 5,00` and leave out the product. When the quote holds every value but not
  the name, code extends it to its own table row, sentence or form block, if exactly one such place names the
  participant. In a form it follows the column on the page. It never adds a value, and it leaves the fact flagged when
  the sentence or column also names another entity.

A fact that fails a check is not dropped. It stays in the output as `flagged`, with its reasons, and is left out of the
card and of ordinary graph use.

## Key Features

- Typed output columns that match the shared knowledge-graph Arrow payload
- Open extraction by default, class-field guidance when a document type is supplied
- Native table rows, label/value tables and checkboxes as code-made facts, with a bounded table-shape check
- One admission check, in batches of 100 names, for every proposed name from every source
- Document-scoped aliases, proved by a quote that holds the full name and sets the short name off in quotation marks
  or brackets
- Code-only number and date value checks, separate from quote checks
- Identical statements within a document share one fact id and keep all of their evidence
- One outcome per chunk (`extracted`, `empty` or `failed`); a failed chunk fails its document so the sink keeps the
  previous revision
- One JSON answer format for every model. Its schema is sent with each request, so a provider that enforces schemas
  cannot return a malformed entry
- The company, person or organisation in a letterhead as the issuer of the document, in a fact of its own
- One smaller retry with the same model; retries of the provider itself stay in the provider adapter
- Inspectable run metadata under `kg_extraction`

## Operator Configuration

```json
{
  "type": "kg_extract",
  "name": "extract_knowledge",
  "config": {
    "provider": "litellm",
    "model_name": "openai/granite4:latest",
    "provider_config": {
      "api_base": "${OLLAMA_API_BASE}",
      "api_key": "${OLLAMA_API_KEY}"
    }
  },
  "depends_on": ["chunk_documents"]
}
```

Request Docling JSON in the upstream extract node so structure facts can be produced:

```json
{
  "type": "extract_operator",
  "name": "extract_content",
  "config": {
    "text_extraction": {
      "provider": "docling_serve",
      "provider_config": {
        "base_url": "http://localhost:5001",
        "additional_formats": ["json"]
      }
    }
  }
}
```

Flow validation reads `text_extraction.provider_config.additional_formats` of the extract nodes that feed this node.
When `json` is missing, or the chunks come from a source whose JSON production cannot be confirmed, it returns a
warning for the node. A declared `content_json` feature alone does not count as proof. The warning does not reject a
text-only flow.

## Parameters

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `provider` | string | Yes | — | `litellm` or `watsonx` |
| `model_name` | string | Yes | — | Model identifier of the provider. Every call of the operator uses this one model |
| `provider_config` | object | No | `{}` | Connection settings from the shared provider schema. `api_key`, `api_base` and `url` may be secret references |
| `chunks_column` | string | No | `chunked_content` | Column that holds the chunk records. Flow validation checks the configured name. Operator discovery lists the default name as the required input column, because it reads that list without the configuration |
| `entities_column` | string | No | `entities` | Upstream entities. Their text values are hints that become name candidates when they occur in a chunk. A missing column means no hints |
| `document_type_column` | string | No | `document_type` | Classified document type. A missing column or a null value means open extraction |
| `context_chars` | integer | No | `300` | Characters of the previous chunk shown as context. At least `0`. Context is never quotable |
| `max_output_tokens` | integer | No | `2048` | Output token limit of every call, including the tokens a reasoning model spends on thinking. An answer that reaches it is cut off and its chunks are asked again in smaller parts. With the default `batch_chars`, use `8192` or more when the model allows it. Above `0` |
| `temperature` | number | No | `0` | Sampling temperature of every call, from `0` to `1` |
| `batch_chars` | integer | No | `8000` | Target characters of chunk text per extraction call. A longer chunk is sent alone and never cut. Above `0` |

Settings that belonged to other designs are rejected by name: `mode`, `from_entities`, `schema_path`, `template`,
`templates`, `docling_graph`, `graph`, `graph_connection`, `connection`, `skip_known_chunks`, `max_chunk_failures`,
`max_retries`, `retries`, `nli`, `pair_gap`, `repair_model`, `estimate_only` and `caption_model`. Keys the framework adds,
such as the job id, are accepted. Invalid settings fail the node before any model call.

The batch sizes of the table-shape check (20 tables, 5 rows, 8 columns, 60 characters per cell), of the admission check
(100 names) and of the card (40 entities and 40 facts) are fixed and are not settings.

## Output Columns

The input columns are returned unchanged and in order, including the ACL column. Existing `kg_*` columns are replaced.

| Column | Content |
| --- | --- |
| `kg_entities` | List of `entity_id`, `name`, `entity_type`, `evidence` and `party_roles`. Ids are deterministic and local to the document. Only names that pass the admission check become entities |
| `kg_facts` | List of facts with `fact_id`, `statement`, `predicate`, ordered `roles`, `attributes_json`, `anchor_kind`, `anchor_id`, `sources`, `evidence`, `disposition` and `flag_reasons` |
| `kg_aliases` | List of short names a document defines for an entity, each with its quote, `disposition` and `flag_reasons` |
| `kg_chunk_status` | One outcome per chunk: `status`, `sources`, `accepted_facts`, `flagged_facts` and `reason` |
| `kg_document_card` | One generated card per document, or null. Inspectable output only: `graph_store` passes it through and does not store it |

The Arrow types are defined once, in `docpipe.core.operators.graph.domain.arrow_schema`, and are shared with
`graph_store`.

### Facts

- `fact_id` is a hash of the document id and the normalized statement (case and every Unicode space folded). Identical
  statements in one document are one fact. Their evidence is merged in chunk order when the predicate, anchor, ordered
  roles, literals and time agree. Otherwise the fact is flagged `conflicting_proposals` and every proposal stays in the
  diagnostics with its own evidence.
- `anchor_kind` is `entity` when the fact has a role for an admitted entity, anchored on the first such role, and
  `document` otherwise. Values that belong to no entity stay literals; no placeholder entity is created.
- `attributes_json` always has exactly three keys. Model and class keys live only under `literals`, so a class field named
  `time` or `diagnostics` cannot overwrite anything:

```json
{
  "literals": {"rent": "EUR 1,200 per month"},
  "time": "from 1 May 2025",
  "diagnostics": {
    "rejected_roles": [],
    "value_checks": [],
    "conflicting_proposals": []
  }
}
```

- Evidence holds the chunk, the quote as written in the chunk, its zero-based span in the chunk text and the native
  element references the quote contains. A quote that is not found keeps the proposed text with null offsets. It is
  evidence for inspection and never grounds an accepted fact.
- Table rows use the predicate `table row`, with the cell texts keyed by their column header path. Label/value rows use
  the label as the predicate. Checkboxes give the fact `option <text>: selected` or `unselected`, anchored on the
  document. Code never attaches a checkbox to a question.

### Flag reasons

| Reason | Meaning |
| --- | --- |
| `quote_not_found` | A quote is not in its chunk |
| `value_not_in_quote` | A number or date of the fact is not in one of its quotes |
| `value_uncheckable` | A value cannot be compared, such as a scale word or an ambiguous format |
| `role_not_in_quote` | A participant is not named in the quote, and the quote could not be extended to one clear place that names it |
| `quote_joins_row_parts` | The quote holds the end of one table row and the start of the next, so its values and names can belong to different rows |
| `role_order_unsupported` | The first role entity is not the first one the quote names, or the statement names the entities in another order than the quote. Both can mean swapped roles |
| `unresolved_role` | A participant is a pronoun or an empty form field, its name was not found in the text, or one answer uses the name for two things; its words stay a literal |
| `role_reference_malformed` | A participant has no name, or the answer did not list it as an entity |
| `admission_failed` | The admission batch of a name failed |
| `schema_violation` | A key is not a class field, a value is outside the field's closed options, or a fact about a closed-choice field has no value |
| `conflicting_proposals` | One statement was proposed with incompatible content |
| `alias_unproved` | The quote does not hold the full name, does not set the short name off in quotation marks or brackets, or the short name is not a usable name |
| `alias_conflict` | One short name was defined for two entities in the document |
| `alias_matches_entity` | The short name equals the normalized name of another admitted entity in the same document. An alias and an entity with the same name are never linked, so a model that lists both for one company needs a manual look |

### Auditing flagged facts

Flagged facts are the audit sample. To check a run, take 100 flagged facts, stratified by `flag_reasons` and by `sources`
(all of them when there are fewer), and for each one read the quote in its chunk, the `value_checks` and `rejected_roles`
diagnostics and its reasons. Also look at a sample of aliases and of entity-anchored and document-anchored facts. A
fact is never silently used or dropped: if an accepted fact is wrong, its quote and checks show why the code accepted it.

### Chunk outcomes

Each chunk has exactly one outcome with the precedence `failed`, then `extracted`, then `empty`. A chunk is `extracted`
when any source proposed something for it, accepted or flagged. An empty list of facts from the model does not turn a
chunk with structure facts into `empty`. A chunk whose elements are all table-of-contents entries is `empty` with the reason `table of
contents` and makes no call. When a chunk has a supplied page grade in `structure.low_grade`, the reason of a `failed` or
`empty` outcome names it, as `low_grade poor`. The grade is copied and never recomputed.

### Metadata

Standard keys (`documents_in_scope`, `processed_docs`, `failed_docs_count`, `failed_docs`, `skipped_docs_count`,
`skipped_docs`, `node_status`) follow the other operators. A run with any failed document ends as
`COMPLETED_WITH_ERRORS`. Extra counts are under `kg_extraction`:

| Key | Meaning |
| --- | --- |
| `accepted_facts`, `flagged_facts` | Unique facts of all documents |
| `entity_anchored_facts`, `document_anchored_facts` | Anchors, counted separately |
| `admitted_names`, `rejected_names`, `alias_conflicts` | Admission and alias results |
| `name_rejection_reasons` | Rejected names per reason given by the admission check |
| `ambiguous_table_rows` | Table rows, or cells of a row, withheld because their evidence span was not unique |
| `entries_left_out` | Entries of model answers that lacked a required field, such as the quote. The other entries of the answer are kept |
| `chunks_extracted`, `chunks_empty`, `chunks_failed` | Chunk outcomes |
| `sources` | Facts per source |
| `calls` | Model calls per stage: `table_shape`, `extraction`, `admission`, `card` |
| `timings_seconds` | Seconds per stage |
| `warnings` | Degradation warnings, such as `missing_structure`, uncertain tables or a failed card |
| `prompt_versions` | Version of each prompt in use |

Supplied page grades and the `low_quality_docs` count stay with the extract node; this operator adds no copy of them.

## Examples

Classified documents with class-field guidance need no extra setting. Put a classifier before the chunker, and keep
the default `document_type_column`:

```json
{
  "type": "document_classifier",
  "name": "classify",
  "config": {
    "provider": "litellm",
    "provider_config": {"model_id": "openai/granite4:latest", "api_base": "http://localhost:11434/v1"},
    "document_types": {"invoice": "Business invoice with line items and totals"}
  },
  "depends_on": ["extract_content"]
}
```

A reasoning model on a vLLM server, with its thinking mode turned on. With the `litellm` provider, `extra_body` is sent
with every request as it is. Its fields and allowed values depend on the server:

```json
{
  "type": "kg_extract",
  "name": "extract_knowledge",
  "config": {
    "provider": "litellm",
    "model_name": "openai/<model>",
    "provider_config": {
      "api_base": "http://localhost:8000/v1",
      "api_key": "${VLLM_API_KEY}",
      "extra_body": {"chat_template_kwargs": {"enable_thinking": true}}
    },
    "max_output_tokens": 16384
  },
  "depends_on": ["chunk_documents"]
}
```

Larger chunks per call, with more context, for a model with a long window:

```json
{
  "type": "kg_extract",
  "name": "extract_knowledge",
  "config": {
    "provider": "watsonx",
    "model_name": "ibm/granite-3-8b-instruct",
    "provider_config": {"url": "https://us-south.ml.cloud.ibm.com", "api_key": "${WATSONX_API_KEY}"},
    "batch_chars": 24000,
    "context_chars": 600,
    "max_output_tokens": 4096
  },
  "depends_on": ["chunk_documents"]
}
```

A flow, `ingest_source -> extract_operator -> chunker -> kg_extract`, is in `sample_flows/operators/kg_extract.json`.
It reads the model endpoint from `OLLAMA_API_BASE` and `OLLAMA_API_KEY`. Validation warns that the flow does not end in a
storage operator; add [graph_store](../storage/graph_store_readme.md) after `kg_extract` to keep the result.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Validation warning that native structure cannot be confirmed | The extract node does not request `json`, or the chunks come from an external source | Add `json` to `text_extraction.provider_config.additional_formats`. Text-only extraction still runs, without table and checkbox facts, and each document adds a `missing_structure` warning |
| `<setting> is not supported` | An option of another design is in the config | Remove it; see the list under Parameters |
| Document failed with `structure_json_missing`, `structure_json_unloadable` or `structure_ref_unresolved` | A row has chunk structure but its `content_json` is absent, broken or lacks a referenced item | Fix the upstream extract and chunk steps. Other documents continue |
| Document failed with `schema: ...` | The document type has no readable class schema with a field list | Fix the class definition or the classification; the operator does not fall back to open extraction |
| Chunk `failed` with `the model answer was malformed` | The answer was no complete JSON object, on the batch and on the smaller retry. Mostly it was longer than `max_output_tokens` | Raise `max_output_tokens`, or use a smaller `batch_chars` |
| Log warning that the model provider does not accept a JSON schema | The provider rejected a request with a schema and answered it without one | Nothing is lost, but the model can now break the format. Use a provider or model that supports JSON schemas if many chunks fail |
| `entries_left_out` is high | The provider does not enforce the schema, or the model leaves required fields empty | Use a provider or model that supports JSON schemas |
| Chunk `failed` with `admission_failed` | The admission batch of a name failed | Check the provider. Names of other batches keep their decisions |
| Many facts flagged `value_not_in_quote` | The model rewrote numbers or dates | Inspect `attributes_json.diagnostics.value_checks`; there is no model repair of a failed check |
| Many facts flagged `role_order_unsupported` | The statement is a passive restatement of the quote | This check compares the order of names and cannot tell a passive restatement from a swap. Only the first role and the statement order are compared, so a swap among later roles is not caught. Inspect the quote |
| `ambiguous_table_rows` is above zero | A row's text occurs twice in its chunk, or its cells are not in column order | The row is left out rather than quoted from a guessed span. Fix the chunking or the table structure upstream |
| Null `kg_document_card` | The card call failed or returned a malformed answer, or the document has no accepted facts and no entities | A warning is in `kg_extraction.warnings`. The extraction itself is unaffected |
| A document is extracted again every run | By design: nothing is remembered between runs, and there is no permanent skip of a failing document | Fix the cause; the next run extracts the document in full |

The operator opens no graph connection, so a missing graph server cannot fail it. Timeouts and rate limits are retried by
the provider adapter, not by this operator. After the provider gives up, the chunk is retried once more on a smaller
piece, and a failure then fails the chunk.

### Known limits

- The issuer comes from the model's reading of the letterhead. A letterhead that the text extraction misses, such as a
  logo, gives no issuer fact. If the text then starts with another name, such as the recipient of a letter, that name can
  be taken for the issuer.
- A number followed by different short words in the statement and in the quote (such as `5 per` and `5 for`) is marked
  `value_not_in_quote`, because the words can be units.
- A quote that covers a whole table row holds all values of that row. A fact that gives the gross price as the net price
  passes when its quote covers both.
- Ordinary words or names that match a month name in another language before a year (such as `Mars 2024`) are marked
  `value_uncheckable`.
- Abbreviated non-English month names (such as `janv. 2024`, `ene 2024`, `Okt 2024`) are not in the CLDR wide list
  and still pass by their year.
- Two things with the same name in one document become one entity, unless the text tells them apart with a bracketed
  qualifier, such as `Alex Lee (tenant)` and `Alex Lee (guarantor)`.
- Structure input validation checks a fixed list of fields; missing integer fields not covered there can still abort
  the batch.
- Role labels swapped between entities that stay in quote order pass the order check because labels are free text.
- Alias definitions with an intervening descriptor phrase such as `Acme Corp, a Delaware corporation (the "Lessor")`
  are flagged `alias_unproved`.
- A quoted second company that shares no word with the full name, or is a single word (such as
  `Acme Holding, or "Beta"` or `Acme Holding, "Beta", signs`), is still accepted on a bare comma or `or` shape when
  the model proposes it as an alias and does not list it under that exact name as an entity. Multi-word sibling names
  that share a word and add a capitalized word (such as `Acme Labs` for `Acme Holding`) are flagged `alias_unproved` on
  those shapes, and any alias equal to another admitted entity name is flagged `alias_matches_entity`.
- The same flag hits a real short name that adds a capitalized word, such as `Acme Corp` for `Acme Corporation` or
  `The Bank` for `Acme Bank Ltd`. Put it in brackets or use `hereinafter` to have it accepted.
- The sibling check reads capitalization from the proposed short name, so a lowercase added word slips. A prefix or
  trailing-dot variant of another listed entity (such as `Beta` for `Beta Ltd`) is not caught by the collision check.
  Bare brackets such as `Acme Holding ("Acme Labs")` stay accepted as a defined term unless `Acme Labs` is also an entity.

## Architecture

```mermaid
graph LR
    A[chunker] --> B[kg_extract]
    B --> C[graph_store]
    B -.-> D[model provider]
```

For each document the operator loads `content_json` once and resolves every native reference before any model call. It
checks the shape of the document's tables in batches of 20. Code then proposes table rows and checkboxes, and the model
proposes entities, aliases, party roles and facts for the chunks in batches. Every proposed name goes through one admission
check. Code assembles entities, aliases and facts, checks quotes, roles and values, merges identical statements and
assigns anchors. One short card call summarizes accepted facts.

Fact sources compose without a mode switch. Template-based extraction is not part of this release. Provider
JSON-schema output, a model verification of failed value checks and a pairing of checkboxes with questions are also not
part of it.
