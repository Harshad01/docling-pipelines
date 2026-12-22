# Proposal

## Why

The upstream pipeline has text/entity extraction and storage operators, but no compute operator that turns chunks into source-backed graph facts. Graph traversal can only be evaluated once extraction avoids noisy entities, missing party identities, unanchored facts and silent extraction loss.

## What Changes

- Add built-in `kg_extract` in category `Extract`: document rows containing chunks in, typed facts, entities, document-scoped aliases and per-chunk outcomes out. It has no graph connection or persistent extraction state: `graph_store` owns the graph, and an edited document is re-extracted in full.
- Compose structure facts from `add-docling-structure-preservation` with open LLM extraction by default, or schema-guided LLM extraction when classification supplies a document class. Fact sources compose, so each can be added or evaluated on its own. Specify the same fact-source boundary for a later docling-graph template source.
- Check table shape in short calls over fixed-size batches of a document's tables: headed rows, label/value rows, a table continuing the one before it, or uncertain/headerless text, so each table is read the right way and long documents stay within bounded requests.
- Apply one specific-thing admission check, in fixed-size batches, to every name proposed by code or model; the same check applies whatever the source, so code and model names meet one standard. Preserve literal values, document anchors, party roles and aliases that are quoted in the document and scoped to it.
- Check quotes against the producing chunk, retain flagged proposals with reasons, report every chunk outcome and document failure, and build a document card only from accepted evidence, so the card never states what the facts do not support.
- Separate arbitrary model/class literal attributes from code-owned validation diagnostics in one fixed JSON envelope.
- Expose about ten operator settings through existing metadata, with no mode, skip, retry or experimental switches.
- Emit bounded live chunk progress (`Chunks Attempted`) and verified accepted fact counts (`Accepted Facts`) during execution through existing job stats live writes and batch aggregation, distinguishing attempted chunks from verified facts and keeping content and secrets out of counters.
- Merge identical statements within a document with all quotes retained, so counts and citations are not duplicated;
  name each `failed` or `empty` chunk's supplied `structure.low_grade` in its outcome reason, with no
  threshold or quality count of its own.
- Check every asserted date/number against its quote by normalized value in code, keeping leading-zero identifiers
  exact and reading Indian digit grouping and currency suffixes,
  flag failures without dropping them, and retain card dates selected only from passing date facts.
- Chunk structure uses the existing optional `content_json` when present, with no new chunker setting; the model
  and quotation checks use the exact plain `chunk` text emitted by the chunker, not the document input format.
- Use structure in the prompt and in code facts: region elements grouped with their page positions (no code-made
  pairs), list lead-ins for continuing chunks, checkbox option text, one quote per table row, empty cells left out
  and no call for table-of-contents chunks. Unicode spaces count as spaces when names and quotes are compared.
- Add frontend operator palette entry under category `Extract`, parameter definition schema, and properties panel exposing the operator's settings (reusing `ProviderFieldsForm` for provider/model configuration), with required-field validation gating and a flow-validation warning based on configured upstream JSON production, distinct from runtime missing-structure warnings.

## Non-goals

Graph writes, graph reads, entity resolution across documents, graph connections, chunk reuse, persistent retry state, alternate-model escalation, model-based evaluation judges, new REST routes or graph visualization pages. No sentence-number quotations, LLM verification/repair of value-check failures, provider structured-output integration, pair-gap extraction, new Docling enrichments or package upgrade. The docling-graph source is specified for composition and evaluated later; it is not implemented here. No retrieval, benchmark framework, or data-card/resolver implementation is added.

## Capabilities

### New Capabilities

- `backend/kg-extract-operator`: Pure document/chunk-to-fact computation, common admission and evidence checks, scoped aliases, verified document cards, Arrow output and failure metadata.

### Modified Capabilities

- `frontend/properties-panel`: Operator palette registration, parameter definition, properties panel configuration body, required-field validation gating, and upstream Docling JSON feature warning for `kg_extract`.

## Impact

Full-stack: Python backend and React frontend.
- Backend: Implementation reaches a new extraction package, shared typed KG payload contract implemented by `add-graph-store-operator` and consumed here, operator registry/constants, existing operator metadata/validation surfaces, existing job-stats live writes and batch aggregation (`batch_aggregator`, `NodeStatsAggregator`, `strategies`), unit/integration fixtures, and operator/reference documentation. It reuses `LLMInferencePort`, the inference factory and `DocumentClassProvider`. No storage adapter or REST signature changes.
- Frontend: Adds palette registration in `frontend/src/data/operatorPalette.json`, parameter definition in `frontend/public/parameterDefs/kg_extract_paramDef.json`, properties panel in `frontend/src/components/PropertiesPanel/CustomPanels/KGExtract/`, registration in `CommonPropertiesPanel.tsx`, and localization strings. Uses Carbon Design System components (`TextInput`, `NumberInput`, `Dropdown`, `InlineNotification`) and tokens. No new BFF routes, `/ui` routing, Redux slices, or SCSS modules required.

Depends on structure fields from `add-docling-structure-preservation`, which composes with upstream `add-docling-chunker-upgrades`. `graph_store` consumes this payload and owns document replacement; extraction success is never a graph commit stamp. Release evaluation runs against the project's evaluation set before and after this change and must not reduce graph or answer quality; intended fixes are listed.

`kg_document_card` is inspectable computation output in this change. Neither this operator nor `add-graph-store-operator` persists or consumes it as a card; a later data-card integration (`add-document-set-data-card`) owns that handoff. No retrieval behavior is claimed until then.
