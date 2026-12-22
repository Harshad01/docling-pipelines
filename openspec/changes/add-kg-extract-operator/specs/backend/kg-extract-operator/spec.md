# Spec Delta

## Purpose

Turn document chunks into inspectable, source-backed entities, facts and scoped aliases without reading or writing a graph. Preserve honest structure, evidence and failure outcomes for a separate graph store.

## ADDED Requirements

### Requirement: Built-in pure extraction operator
`kg_extract` SHALL be a built-in operator in category `Extract`. It SHALL extract every arriving document without graph access, durable completion state, skip-known logic or persistent retry counters. Graph persistence SHALL remain the responsibility of `graph_store`.

#### Scenario: Same document arrives again
- **WHEN** an already processed document arrives at `kg_extract`
- **THEN** all its chunks are processed without querying a graph or skipping by a previous extraction version

#### Scenario: Edited document arrives
- **WHEN** upstream ingestion supplies an edited document
- **THEN** all arriving chunks are extracted, including chunks whose text is unchanged

#### Scenario: Obsolete settings are supplied
- **WHEN** configuration supplies graph connection, skip-known or persistent retry settings (not part of this operator)
- **THEN** validation rejects those settings with an actionable message

### Requirement: Document-row Arrow input
Input SHALL be a `pa.Table` with non-empty string `id` and `chunked_content` containing ordered chunk records, in memory or upstream memmap form. Each chunk SHALL supply `chunk`, `chunk_sequence_number` and `start_index`. Optional `content_json: pa.string()` (nullable serialized Docling document), chunk structure, classifier output, extracted entities and `allowed_users` SHALL be preserved. Invalid document input SHALL fail only that document.

#### Scenario: Memory and memmap agree
- **WHEN** identical chunk records arrive in memory and through the upstream memmap representation
- **THEN** both produce the same logical payload and chunk references

#### Scenario: Missing chunks
- **WHEN** one document lacks readable chunks and another document is valid
- **THEN** the first is recorded as failed with its id and reason and the second is processed

#### Scenario: Malformed chunk identity
- **WHEN** a document has missing or duplicate chunk sequence numbers, blank text or invalid required chunk field types
- **THEN** it fails document validation without borrowing another document's identity

### Requirement: Structure and model text remain separate
The operator SHALL use exactly the plain `chunk` text emitted by the chunker for model input and quote validation. Chunk structure SHALL come from the existing optional `content_json` through native refs, with no new chunker setting. The document input `doc_format` SHALL NOT cause extraction to reconstruct DocLang or another text representation from JSON.

#### Scenario: Plain chunks from a document decoded as DocLang
- **WHEN** the document input uses `doc_format: doclang` and local Docling chunking emits plain chunk text with JSON-derived structure
- **THEN** semantic extraction receives exactly that emitted text without DocLang tags or reserialization, and quotes are validated against that same text

#### Scenario: Emitted chunk text remains authoritative
- **WHEN** chunks arrive from any supported strategy, with or without JSON-derived structure
- **THEN** model input and quote matching use their unchanged `chunk` strings, including configured chunk contextualization, rather than the original document column or serialized JSON

### Requirement: Additive stable Arrow output
The operator SHALL return `([output_table], metadata)` with document rows and original columns preserved, adding typed `kg_entities`, `kg_facts`, `kg_aliases`, `kg_chunk_status` and `kg_document_card`. List columns SHALL use explicit list-of-struct types; absent collections SHALL be `[]`, absent scalar values null. Empty and populated batches SHALL have identical KG types. Existing KG output columns SHALL be replaced, not duplicated.

#### Scenario: No facts in a batch
- **WHEN** one batch produces facts, another produces none and another has zero rows
- **THEN** all KG column types match and the tables can be concatenated

#### Scenario: Preserve upstream data
- **WHEN** input includes `entities`, `transformed_entities`, chunk structure and `allowed_users`
- **THEN** those values remain unchanged alongside the separate KG columns

#### Scenario: Recompute an existing payload
- **WHEN** input already contains KG columns
- **THEN** each KG column is recomputed once and no stale KG values survive

### Requirement: Field-level Arrow payload
The operator SHALL use the fixed Arrow records below for all KG output batches. `str` means `pa.string()`, `i64` means `pa.int64()`, `bool` means `pa.bool_()`, `list<T>` means `pa.list_(T)` and each record means `pa.struct`. `?` marks nullable fields; other fields and list items SHALL be non-null. Absent collections SHALL be `[]`. `attributes_json` SHALL encode the literal/time/diagnostic envelope below, not inferred Arrow fields.

#### Scenario: Declared nested output schema
- **WHEN** any document batch is mapped to Arrow, including an empty batch
- **THEN** the five output columns use these exact records and field order:

| Record | Fields |
|---|---|
| Evidence | `document_id: str`, `chunk_sequence_number: i64`, `quote: str`, `quote_start: i64?`, `quote_end: i64?`, `source_refs: list<str>` |
| Entity | `entity_id: str`, `name: str`, `entity_type: str?`, `evidence: list<Evidence>`, `party_roles: list<str>` |
| Role | `role: str`, `entity_id: str` |
| Fact | `fact_id: str`, `document_id: str`, `statement: str`, `predicate: str`, `roles: list<Role>`, `attributes_json: str`, `anchor_kind: str`, `anchor_id: str`, `sources: list<str>`, `evidence: list<Evidence>`, `disposition: str`, `flag_reasons: list<str>` |
| Alias | `document_id: str`, `entity_id: str?`, `short_name: str`, `full_name: str`, `evidence: Evidence`, `disposition: str`, `flag_reasons: list<str>` |
| Chunk outcome | `chunk_sequence_number: i64?`, `status: str`, `sources: list<str>`, `accepted_facts: i64`, `flagged_facts: i64`, `reason: str?` |
| Card | `kind: str?`, `title: str?`, `summary: str?`, `party_entity_ids: list<str>`, `date_fact_ids: list<str>`, `generated_text: bool` |

- **AND** columns SHALL be `kg_entities: list<Entity>`, `kg_facts: list<Fact>`, `kg_aliases: list<Alias>`, `kg_chunk_status: list<Chunk outcome>`, `kg_document_card: Card?`
- **AND** `sources` SHALL contain only `structure`, `open_llm` or `schema_llm`; `disposition` SHALL be `accepted` or `flagged`; `anchor_kind` SHALL be `entity` or `document`; chunk status SHALL be `extracted`, `empty` or `failed`

#### Scenario: Source reference locators
- **WHEN** a quotation is backed by native element, table or cell structure
- **THEN** `source_refs` preserves unchanged element/table refs and identifies a cell origin with a JSON string locator such as `{"table_ref":"#/tables/0","row":2,"col":1}`; absent native refs yield `[]`, never synthetic locations

#### Scenario: Rejected references stay diagnostic
- **WHEN** proposed roles or aliases target an undeclared or rejected entity
- **THEN** typed fact roles omit that reference, its original role/id/surface text remains in `attributes_json.diagnostics.rejected_roles`, rejected alias targets are null, and the proposal is flagged

#### Scenario: Inconsistent source identity
- **WHEN** a fact, alias or evidence document id disagrees with its row id, or an evidence sequence identifies no input chunk
- **THEN** the document fails validation instead of producing contradictory source references

#### Scenario: Document validation has no usable chunks
- **WHEN** input validation fails before any chunk can be identified
- **THEN** `kg_chunk_status` contains one `failed` outcome with null sequence and the reason rather than an empty success-like list

### Requirement: Literal fields cannot overwrite diagnostics
`attributes_json` SHALL contain exactly the root keys `literals` (object), `time` (source-text TIME string or null) and `diagnostics` (object). Every model/class/native literal key SHALL remain under `literals` unchanged; repeated keys SHALL retain values in order as a list. Only code SHALL write diagnostic arrays `rejected_roles`, `value_checks` and `conflicting_proposals`. Literal keys SHALL NOT be reserved or promoted to those roots.

#### Scenario: Class field collides with a diagnostic name
- **WHEN** a class defines literal fields `time`, `rejected_roles`, `value_checks`, `conflicting_proposals` and `diagnostics`, while extraction also produces TIME and validation diagnostics
- **THEN** the logical payload contains the independent values and diagnostic lists below, and storage/retrieval preserve that envelope without flattening or overwriting it:

```json
{
  "literals": {
    "time": "monthly",
    "rejected_roles": "a class field",
    "value_checks": "408,66",
    "conflicting_proposals": "a source field",
    "diagnostics": "a literal field"
  },
  "time": "1 May 2025",
  "diagnostics": {
    "rejected_roles": [{"role": "party", "model_id": "unknown"}],
    "value_checks": [{"kind": "number", "asserted_literal": "408,66", "result": "passed"}],
    "conflicting_proposals": [{"predicate": "a conflicting assertion"}]
  }
}
```

#### Scenario: No temporal value or diagnostics
- **WHEN** a fact has only ordinary literal fields and no TIME or validation findings
- **THEN** root `time` is null, the diagnostic arrays are empty lists and all ordinary fields remain in `literals`

#### Scenario: Code checks only asserted payload values
- **WHEN** diagnostic records contain numeric offsets or rejected values alongside a fact's literal and TIME assertions
- **THEN** value checking inspects the asserted literal values and root time without treating diagnostic bookkeeping as additional claims

### Requirement: Source-backed party roles and descriptive types
`party_roles` SHALL originate from role assertions in semantic extraction and be supported by that entity's quoted evidence. Entity types SHALL be open descriptive text, not a hard-coded admission vocabulary. The payload SHALL NOT introduce a separate entity description field.

#### Scenario: Unsupported party role
- **WHEN** an extraction response supplies a party role unsupported by the entity's quoted source evidence
- **THEN** that role is omitted with a warning and the operator creates no new supporting facts or description field

### Requirement: Source-backed payload references
Every fact SHALL carry document id, chunk reference, statement, predicate, entity roles, literal attributes, source, quote, evidence disposition and flag reasons. Entities and aliases SHALL carry source document/chunk references and quotes. Entity ids SHALL be document-local; all role references SHALL resolve to admitted entities in that document. No placeholder entity SHALL repair an unresolved reference.

#### Scenario: Dangling model role
- **WHEN** a model fact refers to an undeclared or rejected entity
- **THEN** its surface value is retained as a literal when available, the fact is flagged for the unresolved role, and no placeholder is created

#### Scenario: No recoverable role value
- **WHEN** a model returns an unknown role id without surface text
- **THEN** the fact is retained as flagged with the malformed reference reason and does not become accepted evidence

### Requirement: Fact sources compose without modes
Structure code SHALL always run where native structure exists. Open LLM extraction SHALL be the default for semantic text. Schema-guided extraction SHALL use class fields when upstream classification supplies a non-null document type. Existing extracted entities SHALL be hints, not verified facts. All sources SHALL share admission, quotation, anchoring and disposition checks.

#### Scenario: Unclassified document
- **WHEN** no document type is supplied
- **THEN** structure facts and open LLM facts are combined without a mode switch

#### Scenario: Classified document
- **WHEN** classification supplies a document type whose schema has fields
- **THEN** those fields guide LLM extraction even without a custom `kg_schema`

#### Scenario: Upstream entity hint lacks evidence
- **WHEN** an extracted entity value appears in no producing chunk
- **THEN** it is not promoted to an accepted KG entity or fact solely because it exists in the upstream entities column

#### Scenario: Class schema cannot be loaded
- **WHEN** a non-null document type has no readable valid class schema
- **THEN** that document fails with a schema reason rather than silently switching to open extraction

### Requirement: Template source is explicitly deferred
The fact-source contract SHALL identify docling-graph templates as a later source producing the same proposals and evidence references. This release SHALL advertise only implemented sources and reject attempts to enable templates; it SHALL NOT silently run another source in their place.

#### Scenario: Template source requested before implementation
- **WHEN** a flow requests docling-graph template extraction in this release
- **THEN** validation reports that source as unsupported and no template dependency or model call is introduced

### Requirement: Flow validation checks configured JSON production
Flow validation SHALL inspect configured upstream production for the paths supplying a `kg_extract` node's chunks. A declared `content_json` feature alone SHALL NOT prove JSON was requested. When the effective upstream extraction configuration does not request `json` in `text_extraction.provider_config.additional_formats`, or its production cannot be confirmed, validation SHALL return a node-associated advisory warning rather than a missing-feature error.

#### Scenario: Declared JSON feature without requested output
- **WHEN** upstream metadata declares `content_json` but the contributing extract configuration does not request `json` in `additional_formats`
- **THEN** flow validation returns a warning for the KG node explaining that native structure cannot be confirmed, despite the feature declaration

#### Scenario: Configured JSON output
- **WHEN** every contributing extraction path requests `json` in its effective `additional_formats`
- **THEN** no missing-JSON-production warning is returned, without claiming every runtime row has usable structure

#### Scenario: External source has no confirmed JSON configuration
- **WHEN** the flow supplies chunks from an external source whose JSON production cannot be confirmed from configuration
- **THEN** validation returns an advisory warning and does not invent production from a declared feature or reject otherwise valid text-only extraction

### Requirement: Structured rows require resolvable source JSON
`content_json` SHALL remain optional for text-only rows. If a row carries native chunk structure, its JSON SHALL load as the same document and every consumed native ref SHALL resolve there before model calls. Missing/null JSON, unloadable JSON or unresolved refs SHALL fail that document explicitly, retaining its row and failed chunk outcomes. Other documents SHALL continue; unresolved observations SHALL NOT be silently dropped or guessed.

#### Scenario: Structured row lacks JSON
- **WHEN** a row carries native structure but `content_json` is absent or null
- **THEN** it is recorded failed with `structure_json_missing` before model calls and cannot publish a partial replacement

#### Scenario: Structured row has malformed JSON
- **WHEN** a row carries native structure but its `content_json` cannot load as a Docling document
- **THEN** it is recorded failed with `structure_json_unloadable`, while independent valid documents continue

#### Scenario: Native reference is unresolved
- **WHEN** a structured row references an element, region, table or lead-in missing from its loadable JSON
- **THEN** it is recorded failed with `structure_ref_unresolved`, naming the chunk/ref in sanitized diagnostics rather than omitting the observation

#### Scenario: Text-only row has no structure or JSON
- **WHEN** a valid row has emitted chunk text but no native structure and no `content_json`
- **THEN** semantic extraction continues using that text, emits an actual-runtime `missing_structure` warning and invents no structure facts

### Requirement: Structure facts use native relationships
Structure facts SHALL consume the additive chunk fields from `add-docling-structure-preservation`: heading paths, native elements, table cells, regions, lists and checkbox state. Code SHALL assert only relationships proved by those fields; it SHALL NOT infer pairs from region membership, business roles from position, or semantic entities from labels. Text without structure SHALL remain eligible for LLM extraction with a visible degradation warning.

#### Scenario: Form region alone
- **WHEN** native elements share a `key_value_area` with no explicit field link
- **THEN** code preserves region context but does not invent label/value pairs

#### Scenario: Native list
- **WHEN** native metadata supplies list ancestry, ordinal and lead-in
- **THEN** structure facts retain those observations without reparsing list markers or inventing semantic relationships

#### Scenario: Checkbox state without field link
- **WHEN** native metadata supplies a selected or unselected checkbox with its element ref
- **THEN** code emits one document-anchored fact stating the checkbox item's own option text and `selected` or `unselected`, quoting that option text with the element ref in `source_refs`, and does not associate it with a field or question

#### Scenario: Runtime structure is missing
- **WHEN** a runtime row has emitted text but absent or null chunk structure, even though flow validation confirmed JSON configuration
- **THEN** extraction reports `missing_structure` for that document and processes the emitted text without manufacturing structure; the runtime warning is independent of the flow warning

### Requirement: Role assignments are supported by the fact quote
Every entity placed in a fact's `roles` SHALL be supported by that fact's supporting quote: the entity's admitted name or a proved document-local alias SHALL occur in the quote (after case and Unicode-space normalization). Name presence in a quote SHALL NOT by itself certify a reversed or swapped role assignment. An unsupported role assignment SHALL keep the fact flagged and inspectable, excluded from accepted evidence and cards, without discarding the fact or substituting another entity.

#### Scenario: Role supported by proved local alias
- **WHEN** a fact assigns `Acme Corp` to role `lessor` and the quote states `The Lessor leases Unit 12 to the Lessee.`, with a proved document-local alias linking `Lessor` to `Acme Corp`
- **THEN** the role grounding check accepts that role reference through the proved local alias

#### Scenario: Role entity missing from fact quote
- **WHEN** a fact assigns `Unit 12` to a role while its quote says only `The Lessee may not sublet the unit.` and no proved local alias links `the unit` to `Unit 12`
- **THEN** the fact is retained as flagged `role_not_in_quote` and excluded from accepted evidence and document cards

#### Scenario: Reversed role assignment
- **WHEN** a chunk states `A paid B` and extraction proposes `B paid A` with roles `payer: B` and `payee: A`
- **THEN** substring presence of both names in the quote does not certify the fact; the reversed assignment is flagged as an unsupported role and excluded from accepted evidence

### Requirement: Region elements are grouped for the model
Where native structure gives an explicit key/value link, code SHALL emit the paired fact with both element refs (and `region_ref` when present) in `source_refs`. Otherwise, the prompt SHALL group each region's elements in reading order with text and page position, and pairs SHALL come only from model facts under common quote and value checks, never geometry or membership alone. Evidence quoting a region element SHALL carry the region ref in `source_refs`.

#### Scenario: Explicit native key/value link
- **WHEN** native structure supplies an explicit key/value link between a label element and a value element inside a region
- **THEN** code emits the paired structure fact with both element refs and `region_ref` in `source_refs` under the common quote and value checks, without inferring pairs for other unlinked elements in that region

#### Scenario: Labels and values separated in reading order
- **WHEN** a bill region lists the labels `Account Number` and `Statement Date` first and the values `0123456789` and `Jun 03 2026` after them
- **THEN** the prompt shows the four elements of that region with their page positions, code creates no pair, and a model fact pairing `Statement Date` with `Jun 03 2026` is accepted with the region ref in `source_refs` when its quote and value checks pass

#### Scenario: Element outside a region
- **WHEN** a chunk element has `region_ref` `null`
- **THEN** it is not listed in a region block and its text reaches the model only as chunk text

### Requirement: List lead-in reaches a continuing chunk
When a chunk holds list items whose `lead_in_ref` is not an element of that chunk, the semantic prompt SHALL give the item's `lead_in_text` as context for that chunk. Lead-in context SHALL NOT be quotable; facts SHALL still quote only the producing chunk.

#### Scenario: Obligation list continues into the next chunk
- **WHEN** `The tenant shall:` is in chunk 1 and its list items continue into chunk 2
- **THEN** chunk 2's prompt block carries `The tenant shall:` as lead-in context, and chunk 2's facts quote only chunk 2's text

### Requirement: Table-of-contents chunks make no call
A chunk whose `structure.elements` all have label `document_index` SHALL receive outcome `empty` with reason `table of contents`, and SHALL NOT be sent to any model call or produce facts.

#### Scenario: Contents page
- **WHEN** a chunk contains only a `document_index` element listing sections and page numbers
- **THEN** it has zero facts, outcome `empty` with that reason, and no model call includes it

### Requirement: Bounded table-shape check
For a document containing tables, extraction SHALL send its distinct tables in document order to short shape-check calls in fixed-size batches, each entry holding a table's identity and first rows. A headed table SHALL use row facts; a label/value table SHALL use one field fact per row; uncertain or headerless tables SHALL be read as text by the semantic source. Documents without tables SHALL make no shape-check call.

#### Scenario: False Docling header flag
- **WHEN** Docling marks the first row of a label/value table as a header but the shape check identifies label/value rows
- **THEN** extraction emits field facts per row instead of nonsensical headed row facts

#### Scenario: Several tables
- **WHEN** a document has five distinct tables across multiple chunks and the batch size is larger than five
- **THEN** exactly one shape-check call covers the five table identities without per-table calls

#### Scenario: Long document with many tables
- **WHEN** a document has more distinct tables than one batch holds
- **THEN** the number of shape-check calls is the table count divided by the batch size, rounded up, and every table is answered by exactly one call

#### Scenario: Uncertain shape
- **WHEN** the check returns uncertain or no header for a table
- **THEN** that table is passed to semantic extraction as text with its native provenance

#### Scenario: Shape check fails
- **WHEN** the call fails, is malformed or omits a table identity
- **THEN** affected tables are explicitly reported as uncertain with the reason and read as text, never silently treated as headed tables

#### Scenario: Provider context-limit error
- **WHEN** the provider rejects one shape-check batch for exceeding its context limit
- **THEN** only that batch's tables are reported through the uncertain-table/text route, other batches keep their verdicts, and no capacity prediction or extra shape-check call is made

#### Scenario: No table
- **WHEN** a document contains only prose
- **THEN** it makes zero table-shape calls

### Requirement: Table continued across pages keeps its header
The shape check SHALL allow the verdict `continues` naming an earlier table in the same request, for a headerless table that carries on that table. When the named table is `headed`, the continuing table's rows SHALL use its column header path with their own native refs. Any other target SHALL make the continuing table `uncertain`. Code SHALL apply no geometry rule.

#### Scenario: Two-page table
- **WHEN** table T is `headed` and the next table, without a header row, is answered `continues T`
- **THEN** its row facts carry T's column headers and their own table and cell refs

#### Scenario: Invalid continuation target
- **WHEN** a table is answered `continues` with a later table, an unknown table, a table outside the request or a table that is not `headed`
- **THEN** that table is `uncertain`, read as text, and no header is borrowed

### Requirement: Table facts preserve real cells and chunk ownership
Table facts SHALL preserve row headers, row sections, header ancestry and merged-cell origin/span identity. Expanded copies of one cell SHALL NOT be treated as independent observations or summed. Each accepted row fact SHALL quote its producing chunk; evidence spanning chunks SHALL produce separate source-backed observations rather than being falsely grounded to the first chunk.

#### Scenario: Merged financial cell
- **WHEN** one amount cell spans three expanded positions
- **THEN** its fact retains one source-cell identity and the amount is not counted three times

#### Scenario: Table continuation
- **WHEN** table rows span several chunks
- **THEN** row facts reference the chunks actually containing their quoted cells

#### Scenario: Section heading in table
- **WHEN** a native row-section cell has no explicit total relationship
- **THEN** code retains the section observation and does not infer that it is a total

### Requirement: A table row is quoted as one span
A structure row fact SHALL quote the contiguous span from its first to last non-empty cell only when `table_ref`, non-expanded origin cells and occurrence order identify one unique span in the owning chunk. All row values SHALL be checked against that span. If alignment stays ambiguous or cells are out of order, code SHALL emit only individually verified cell facts asserting their own values.

#### Scenario: Line item row
- **WHEN** a headed invoice row has quantity `2`, unit price `150.00` and amount `300.00` in order in the chunk text
- **THEN** one row fact is accepted whose single quote holds the three values, and its value checks pass against that quote

#### Scenario: Repeated identical row text resolves uniquely or falls back to cells
- **WHEN** a chunk contains two identical rows with the same cell texts and `table_ref`, origin cells and occurrence uniquely identify each row's span
- **THEN** each row fact quotes its own distinct span; when alignment stays ambiguous and cannot isolate one unique span for a row, code emits only individually verified cell facts rather than borrowing text from another row

#### Scenario: Cells out of order in the chunk text
- **WHEN** a row's cell texts do not occur in order within one contiguous span of the producing chunk
- **THEN** code emits one fact per non-empty cell, each quoting and asserting only its own value

#### Scenario: Empty cells
- **WHEN** a row has empty cells
- **THEN** its fact asserts no attribute for them, and their native cells stay listed in the input structure unchanged

### Requirement: One admission check for all names
Every entity name proposed by any source SHALL pass the same specific-thing admission check. Particular people, organisations, legal parties and identifiable objects SHALL be eligible regardless of source or unknown type. Labels, amounts, dates and blanks SHALL remain literals. Rejected names SHALL NOT create nodes; their factual text SHALL remain available as literal evidence or flagged proposals.

#### Scenario: Company proposed by table code
- **WHEN** a table cell names a particular company
- **THEN** it goes through the same admission check as a model-proposed company and can become an entity

#### Scenario: Generic heading and amount
- **WHEN** code or model proposes `Coverage`, `$2M` or a blank template field as an entity
- **THEN** the check evaluates specificity from source context and keeps non-specific labels and values as literals

#### Scenario: Unknown type and specific referent
- **WHEN** a proposed name identifies a particular case or document but has unknown type
- **THEN** unknown type alone does not reject the entity

#### Scenario: Admission step fails
- **WHEN** a shared typing/admission batch fails or returns an invalid decision
- **THEN** that batch's names are not admitted, no source bypasses admission, and the document is recorded failed

### Requirement: Admission runs in bounded batches
Candidate names SHALL be sent to the admission check in fixed-size batches with the same prompt and decision rule. A failed or malformed batch SHALL leave only its own names unadmitted, with reason `admission_failed` and facts naming them flagged; decisions of other batches SHALL stand. The document SHALL still be recorded failed, so the sink does not replace a previous revision with a partial one.

#### Scenario: Long document
- **WHEN** a sixty-page document has more candidate names than one batch holds
- **THEN** the number of admission calls is the candidate count divided by the batch size, rounded up, and each candidate is decided exactly once

#### Scenario: One batch hits a context limit
- **WHEN** the provider rejects one admission batch with a context-limit error
- **THEN** names in other batches keep their decisions, names in the failed batch stay literals with `admission_failed`, and the document is recorded failed once

### Requirement: Parties and aliases remain document-scoped
Extraction SHALL propose document parties as entities with their evidenced roles. Aliases SHALL be admitted only when both names occur in the quoted evidence and identify the same referent in that document. Pronouns SHALL NOT be aliases. Ambiguous short names SHALL remain flagged and unlinked. Name comparison SHALL ignore case, spacing and type only within one document, without cross-document identity claims.

#### Scenario: Defined party
- **WHEN** a chunk explicitly defines `Acme Corp` as `Lessor`
- **THEN** Acme is proposed as a party entity and a quoted alias records both names, document id and chunk reference

#### Scenario: Alias proposal call count
- **WHEN** semantic extraction proposes an alias definition
- **THEN** that proposal is returned in the same extraction response, with no separate alias-proposal call

#### Scenario: Alias conflict
- **WHEN** one document defines the same short name for two different parties
- **THEN** neither alias link is accepted and both proposals retain the conflict reason

#### Scenario: Same alias in different documents
- **WHEN** two documents use `Lessor` for different organisations
- **THEN** their aliases stay separate and do not imply shared identity

#### Scenario: Pronoun or unsupported expansion
- **WHEN** the model proposes `it` as an alias or an expansion whose full name is absent from the quote
- **THEN** the alias is flagged and cannot supply an accepted identity link

#### Scenario: Parent and subsidiary
- **WHEN** a document mentions `Ameren` and `Ameren Illinois` without identity proof
- **THEN** extraction keeps them distinct rather than merging on similar wording

### Requirement: Same-name mentions are checked before local deduplication
Extraction SHALL retain each mention's source span before deduplicating candidates or assigning document-local entity ids. When source contexts for same-name mentions support distinct referents, extraction SHALL split them or flag the ambiguity rather than collapsing them under one id. Type-free local name matching SHALL apply only to genuinely identical local mentions.

#### Scenario: Two distinct referents share one name in one document
- **WHEN** one document mentions two distinct people both named `Alex Lee` in incompatible contexts (such as different identifiers, roles or parties)
- **THEN** their mention spans are preserved before deduplication, the two referents stay separate or flagged as ambiguous, and their facts are not merged onto one local entity id

#### Scenario: Identical local mentions match without relying on type
- **WHEN** two mentions in one document share the same normalized name and their source contexts refer to the same referent with differently phrased or absent entity types
- **THEN** they deduplicate to one local entity id with both source spans retained

### Requirement: Unicode spaces are normalized
Name comparison, candidate deduplication, statement merging and quote matching SHALL treat every Unicode space character, such as no-break space U+00A0, as a space before whitespace normalization. Original text SHALL remain unchanged in the output.

#### Scenario: No-break spaces in a name
- **WHEN** one chunk names `General\u00a0Electric\u00a0Capital Corporation` and another names `General Electric Capital Corporation`
- **THEN** both are one candidate name in that document, and a quote containing the no-break spaces matches a model quote written with ordinary spaces

### Requirement: Every fact has an honest anchor
Every output fact SHALL have an entity anchor referencing an admitted entity or a document anchor referencing its own document. Literal-only observations SHALL use document anchors. Rejected endpoints SHALL become literals where possible, never placeholder entities. Entity-anchored and document-anchored fact counts SHALL be reported separately.

#### Scenario: Literal field without entity
- **WHEN** a verified field states an invoice amount but names no admitted entity
- **THEN** its fact is document-anchored and the amount stays literal

#### Scenario: Relation has an admitted party
- **WHEN** a fact has a valid role for an admitted party
- **THEN** its entity anchor references that party and its document/chunk provenance is retained

### Requirement: Quotes are checked against the producing chunk
Every source SHALL check quotations against the producing chunk with whitespace normalization only. Accepted quotes SHALL have recoverable source spans; fuzzy similarity alone SHALL NOT certify a quotation. Prior-chunk context, card text, classification and file timestamps SHALL NOT substitute for chunk evidence. A failed quote check SHALL retain the proposal as flagged with its reason.

#### Scenario: Invented quote
- **WHEN** a model returns text not present in the producing chunk
- **THEN** the fact is flagged `quote_not_found` and is excluded from accepted evidence

#### Scenario: Context-only quote
- **WHEN** a quote matches only the previous chunk used as context
- **THEN** it cannot ground a fact to the current chunk

#### Scenario: Structure text is not a contiguous quote
- **WHEN** code joins distant cells into a synthetic quote absent from the chunk
- **THEN** it emits separate checked observations or retains the proposal as flagged instead of assigning a perfect match

#### Scenario: Whitespace variation
- **WHEN** the model quote differs only in whitespace from a contiguous span of the producing chunk
- **THEN** the check accepts it and retains the original source span

### Requirement: Flagged evidence remains inspectable
Facts and aliases SHALL expose `accepted` or `flagged` disposition with explicit reasons. Flagged items SHALL remain in output and metadata counts, excluded from card inputs and ordinary graph use. Quote verification SHALL NOT be described as semantic entailment or numeric/date value verification. Extraction SHALL NOT silently use or discard flagged proposals.

#### Scenario: Quoted claim has a validation problem
- **WHEN** a quote exists but its fact has an invalid role or schema violation
- **THEN** the fact stays flagged, counted and inspectable without being included in the card's accepted evidence

#### Scenario: Flag audit
- **WHEN** a maintainer inspects a run with flagged facts
- **THEN** source, document, chunk, proposal and reasons are available for a stratified 100-fact audit, or all flagged facts if fewer

### Requirement: Every asserted date and number is checked in code
Every date or number asserted in a fact SHALL occur by normalized value in each supporting quote. Code SHALL apply the check to all sources, separately from quote-presence checking, before fact acceptance. Assertion fields SHALL include statements, `attributes_json.literals` values, root `attributes_json.time` and role/entity surface values, excluding machine ids, source positions and diagnostics. The check SHALL make no LLM call.

#### Scenario: Real quote with invented number
- **WHEN** a fact asserts 409 but its authentic quote states only 408.66
- **THEN** the fact is retained as flagged `value_not_in_quote` and is excluded from ordinary graph/card use

#### Scenario: Equivalent number formats
- **WHEN** a fact contains 408.66 and its quote contains 408,66 with the same decimal value
- **THEN** code accepts that value comparison without rewriting either original string

#### Scenario: Code source follows the same check
- **WHEN** structure code proposes a row fact containing a date or number
- **THEN** it passes the same quote-value check as a model fact, with no source-specific bypass

#### Scenario: Values cannot be borrowed across evidence
- **WHEN** a required value is absent from one supporting quote but present only in another quote or preceding context
- **THEN** that evidence check fails and the deduplicated fact stays flagged with all quotes and check results retained

#### Scenario: No numeric or date claim
- **WHEN** a fact asserts no date or number
- **THEN** the value check requires no numeric/date match and introduces no model call

### Requirement: Normalized comparison preserves value and precision
Number checks SHALL compare exact decimal values with supported sign, decimal and grouping normalization, without rounding or arithmetic inference. Date checks SHALL compare calendar components at their stated precision. Ambiguous notation SHALL retain plausible candidates and require a matching quoted interpretation; missing or unsupported values SHALL NOT silently pass. Original fact and quote text SHALL remain unchanged.

#### Scenario: Ambiguous separator
- **WHEN** a fact or quote contains `1,234`
- **THEN** code retains its plausible decimal/grouping interpretations and accepts only when at least one matches a quoted value

#### Scenario: Equivalent calendar dates
- **WHEN** a fact asserts `6 Aug 2024` and its quote states `06.08.2024`
- **THEN** code accepts the matching calendar value without requiring identical date spelling

#### Scenario: Insufficient date precision
- **WHEN** a fact asserts a full calendar date but its quote supplies only the year
- **THEN** the invented month/day cannot pass the date-value check

#### Scenario: Invalid or unsupported value
- **WHEN** a date/number assertion cannot be parsed into a supported valid value
- **THEN** its fact remains flagged `value_uncheckable` rather than being certified, silently discarded or sent to a verifier model

### Requirement: Identifiers and regional number formats
Leading-zero integers SHALL compare as exact digit strings. Digit grouping SHALL accept one separator with three digits last and middle groups all two or all three digits. Magnitude parsing SHALL ignore adjacent currency markers and trailing `/-`, without reading `Rs.` as a decimal point. Separately, asserted currency or units SHALL match the same field's evidence (no guessed conversion); conflicts flag `value_not_in_quote`, unresolved units or scale words flag `value_uncheckable`.

#### Scenario: Matching currency or unit
- **WHEN** a fact asserts `EUR 1,200` and its supporting quote for that same field states `EUR 1,200`
- **THEN** both the numeric comparison and the separate currency/unit check pass

#### Scenario: Conflicting currency or unit
- **WHEN** a fact asserts `USD 50` and its same-field supporting quote states `EUR 50`, or asserts `5 kg` against `5 g`
- **THEN** the separate currency/unit check fails and flags the fact `value_not_in_quote` without converting or guessing

#### Scenario: Unresolved currency or unit
- **WHEN** a fact asserts an explicit currency or unit whose agreement cannot be resolved from the same field's evidence
- **THEN** the fact is flagged `value_uncheckable` rather than silently accepted

#### Scenario: Leading zeros
- **WHEN** a fact asserts `8` and its quote states `0008`, or a fact asserts `0123456789` and its quote states `0123456789`
- **THEN** the first fails `value_not_in_quote` and the second passes

#### Scenario: Indian digit grouping
- **WHEN** a fact asserts `1610004` and its quote states `Rs. 16,10,004`
- **THEN** the value check passes

#### Scenario: Currency suffix
- **WHEN** a fact asserts `500` and its quote states `Rs.500/-`
- **THEN** the value check passes

#### Scenario: Scale word
- **WHEN** a fact asserts `2000000` and its quote states `$2M`
- **THEN** the fact is flagged `value_uncheckable`

### Requirement: Value-check failures remain inspectable
Failed value checks SHALL retain the fact, all evidence and explicit flag reasons, excluded from ordinary graph/card use. `attributes_json.diagnostics.value_checks` SHALL preserve asserted literal, value kind, normalized candidates, evidence-list index and result/reason. Failed checks SHALL NOT trigger LLM verification, repair or automatic deletion; they SHALL NOT by themselves mark the document extraction failed.

#### Scenario: Value check fails without a document-stage error
- **WHEN** extraction succeeds but a fact fails its numeric/date check
- **THEN** that fact remains inspectable and counted as flagged, other accepted facts remain usable and no verification/repair LLM call is made

### Requirement: Complete per-chunk outcomes
Every chunk SHALL have one combined outcome across sources: `failed` if any required stage covering it failed; else `extracted` if any completed source parsed a proposal (accepted or flagged); else `empty` when all completed sources yielded zero proposals. A model `NONE` SHALL NOT turn valid structure facts into `empty`. Malformed or looping answers SHALL NOT become `empty`. Bounded same-model recovery SHALL remain local and never hide final failure.

#### Scenario: Valid empty extraction
- **WHEN** a source returns a valid response with no facts for a chunk
- **THEN** its outcome is `empty`, with zero accepted facts and no document failure

#### Scenario: Mixed structure facts and empty model response
- **WHEN** structure code produces at least one valid fact for a chunk and the semantic model returns a valid `NONE` for that chunk
- **THEN** the chunk outcome is `extracted` (not `empty`), `sources` records both sources, and the structure facts are retained

#### Scenario: Required stage failure overrides parsed proposals
- **WHEN** structure code produces a valid fact for a chunk and a required stage covering that chunk fails (such as an unresolved semantic response error or an admission batch failure affecting a name from that chunk)
- **THEN** the chunk outcome is `failed` with its failure reason, the document is recorded failed once, and parsed proposals remain inspectable without publishing a partial replacement

#### Scenario: Zero proposals across all completed sources
- **WHEN** structure code and semantic extraction both complete cleanly for a chunk with zero parsed proposals
- **THEN** its outcome is `empty`

#### Scenario: Broken model answer
- **WHEN** a chunk response loops or is malformed
- **THEN** one smaller same-model attempt is allowed and an unresolved error leaves that chunk `failed` with the reason

#### Scenario: Provider timeout
- **WHEN** one chunk times out while other chunks succeed
- **THEN** successful proposals remain inspectable and the failed chunk is never reported as empty or extracted

### Requirement: Document failures do not stop the run
Any failed chunk or document-stage failure SHALL record that document once through standard failed-document metadata. Other documents SHALL continue. Failed documents SHALL retain their original row and explicit failure outcomes so the sink can refuse replacement. Success in extraction SHALL NOT imply successful graph persistence.

#### Scenario: Partial document failure
- **WHEN** two chunks fail in a thirty-chunk document
- **THEN** its row retains all thirty outcomes, its id is recorded failed once, and another document proceeds

#### Scenario: New invocation after failure
- **WHEN** the failed document arrives again
- **THEN** all its chunks are processed with no permanent-failure skip state

### Requirement: Standard metadata and useful extraction counts
Metadata SHALL include standard total, processed, failed, skipped and node-status fields, plus accepted/flagged facts, admitted/rejected names, alias conflicts, entity/document anchors, chunk outcomes, sources, warnings and stage timings. Any document failure SHALL yield `COMPLETED_WITH_ERRORS`; clean or empty input SHALL yield `COMPLETED`. Error text SHALL be sanitized.

#### Scenario: Mixed result
- **WHEN** one of three documents fails
- **THEN** total is three, processed is two, failed count is one, its id/name/reason is recorded and node status is `COMPLETED_WITH_ERRORS`

#### Scenario: Empty table
- **WHEN** an empty input table has the declared input columns
- **THEN** output has the typed KG columns, zero counters, `COMPLETED` status and no LLM calls

#### Scenario: Standard metadata field names
- **WHEN** metadata is returned for a completed invocation
- **THEN** base counters use upstream `documents_in_scope`, `processed_docs`, `failed_docs_count`, `failed_docs`, `skipped_docs_count`, `skipped_docs` and `node_status`, with KG diagnostics under `kg_extraction`

### Requirement: Bounded live chunk and fact progress
While `kg_extract` runs with job-tracking context, it SHALL emit bounded periodic live updates of integer counters (`chunks_total`, `chunks_attempted`, `accepted_facts`) under transient `kg_progress` via existing job stats writes without content or secrets. Aggregation SHALL strip `kg_progress`, expose `Chunks Attempted` and `Accepted Facts`, and deep-merge `kg_extraction`.

#### Scenario: Live chunk progress updates during document extraction
- **WHEN** `kg_extract` processes a document across multiple semantic chunk batches with job tracking active
- **THEN** `chunks_attempted` advances as ToC chunks are skipped and semantic batches complete, live writes are time-throttled per batch, and `Chunks Attempted` renders `<attempted> of <total> (<pct>%)` (or `(more in queue)` when batches are pending)

#### Scenario: Attempted chunks remain distinct from verified facts
- **WHEN** a document has completed semantic chunk batches proposing raw facts before admission, quote, role, and value checks finish
- **THEN** `chunks_attempted` reflects those attempted chunks while `accepted_facts` excludes unverified proposals and flagged facts, incrementing only from verified `accepted` facts after checks complete

#### Scenario: Multi-batch aggregation combines running and finished batches
- **WHEN** a `kg_extract` node has completed batches with `kg_extraction`, running batches with `kg_progress`, and pending batches
- **THEN** `aggregate_batch_node_stats` sums `chunks_attempted`, `chunks_total`, and `accepted_facts` across started batches, formats `Chunks Attempted` with `(more in queue)` while batches remain pending, exposes `Accepted Facts`, removes transient `kg_progress`, and deep-merges `kg_extraction` across finished batches

#### Scenario: Live progress degrades safely without job context or on store errors
- **WHEN** `job_run_id` or `node_id` is absent, or the job stats update raises an error
- **THEN** progress tracking does not fail the node, add provider calls, or disclose content or secrets

### Requirement: Identical statements retain all document evidence
Within one document, case/whitespace-identical statements SHALL share one fact id. Code SHALL compare `predicate`, anchor, ordered `roles`, `literals` (with order) and root `time` before merging evidence lists and sources. Near wording and different documents SHALL NOT merge. Incompatible proposals SHALL stay one flagged fact under that id, each preserved with its own evidence in `attributes_json.diagnostics.conflicting_proposals`, never cross-attached to another quote.

#### Scenario: Repeated fact across chunks and sources
- **WHEN** structure and semantic extraction propose case/space variants of one statement in two chunks of a document with matching predicate, anchor, ordered roles, literals and time
- **THEN** one fact contains the evidence from both chunks and both source names, with no single owning-chunk shortcut

#### Scenario: Same wording in different documents
- **WHEN** two documents contain the same normalized statement
- **THEN** each document retains its own fact and evidence without cross-document merging

#### Scenario: Similar wording and conflicting interpretations
- **WHEN** two statements differ beyond case/space, or identical wording has conflicting predicates or roles
- **THEN** near-worded statements stay separate, while identical wording remains one flagged fact preserving the conflicting proposals in literal diagnostics

#### Scenario: Identical wording with conflicting literal or time values
- **WHEN** two proposals in one document share the same normalized statement (such as `Fee applies`) but differ in anchor, ordered roles, literal values (including order) or root `time`
- **THEN** they remain under the single statement id with disposition `flagged`, each incompatible proposal is stored as a separate diagnostic entry paired only with its own evidence, and neither value is attached to or checked against the other proposal's quote

### Requirement: Per-chunk page grade is reported, not judged
The operator SHALL read the already-computed page grade from `structure.low_grade`, without recalculating `structure.pages`. A `failed` or `empty` outcome SHALL name that supplied non-null grade in its `reason`. It SHALL NOT add quality detection, thresholds, readability rules, OCR retry, skips or a quality count; `low_quality_docs` SHALL stay upstream-owned. Missing grades SHALL stay missing.

#### Scenario: Failed chunk on a poor page
- **WHEN** a chunk on pages 3 and 4 fails with supplied `structure.low_grade: "poor"`
- **THEN** its outcome reason names the failure and `low_grade poor`, and the chunk was still sent to extraction

#### Scenario: Weak page graded fair
- **WHEN** every chunk of a garbled scanned document has page `low_grade` `fair`
- **THEN** extraction runs normally, `empty` and `failed` outcomes name `low_grade fair`, and no threshold flags the document

#### Scenario: No page grade
- **WHEN** a chunk has no `structure` or its supplied `structure.low_grade` is null
- **THEN** its outcome reason carries no grade text and no grade is derived from text or the document grade

#### Scenario: Upstream count stays upstream
- **WHEN** the extract node reports `low_quality_docs` in its node metadata
- **THEN** extraction adds no duplicate count line or per-document warning to `kg_extraction`

### Requirement: Document cards add no evidence
The optional card output SHALL summarize only accepted document evidence after extraction. Kind SHALL use classifier type when present, otherwise the model's description; parties SHALL be selected from admitted entities. Title and summary SHALL be marked generated text. No new fact or alias SHALL originate from the card. `date_fact_ids` SHALL select only accepted facts with passing date-value checks.

#### Scenario: Card invents party
- **WHEN** a card response proposes a party id absent from admitted entities
- **THEN** that field is left empty with a warning and no entity is created

#### Scenario: Card attempts new field fact
- **WHEN** the card summary mentions a new amount or party relationship
- **THEN** it is not emitted as a fact or used as quote evidence

#### Scenario: Card input on a long document
- **WHEN** a document has more accepted facts than the card input bound
- **THEN** one card call is made with the bounded input in chunk order, so the call size does not grow with the document

#### Scenario: Card call fails
- **WHEN** the summarization call fails or is malformed
- **THEN** the card is null with a warning while successful extraction remains available

#### Scenario: Card selects a value-checked date
- **WHEN** an accepted fact contains a date whose code-only value checks pass against all supporting quotes
- **THEN** its fact id is eligible for `date_fact_ids`, with the original date and quote retained on that fact

#### Scenario: Card proposes an unchecked or failing date
- **WHEN** a card response selects a fact with no passing date check, any failed check or a flagged disposition
- **THEN** that selection is omitted with a warning and creates no new date fact; `date_fact_ids` is empty when no eligible date exists

#### Scenario: Card consumer in this change
- **WHEN** this change produces `kg_document_card` and passes its table through graph-store
- **THEN** the card remains inspectable computation output, with no card persistence or retrieval consumer until the later data-card integration

### Requirement: Small provider-independent configuration
Operator metadata SHALL expose only the ten settings documented in design, with valid defaults and type/range checks. LLM access SHALL use upstream inference providers through their port. Validation SHALL reject missing model/provider, invalid limits and incompatible settings before calls; switching to another supported provider SHALL not require extraction-code changes.

#### Scenario: Provider changes
- **WHEN** a flow changes between configured `litellm` and `watsonx` inference providers
- **THEN** extraction uses the selected upstream adapter with the same fact contract

#### Scenario: Invalid configuration
- **WHEN** model/provider is absent or a configured limit has an invalid type or range
- **THEN** flow validation names the parameter and no LLM call occurs
