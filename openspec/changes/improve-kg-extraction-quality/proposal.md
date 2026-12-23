# Proposal

## Why

The extractor finds many true facts and then rejects them. In one library of 20 invoices it rejected 208 of 516 facts, and the rejected ones are mostly the useful ones: "Palmer Ltd has Tax Id 924-71-1106" was rejected, while "Tax Id is 924-71-1106" was kept. A reader of the graph then finds values without knowing whose they are.

The causes are few:

- The model quotes `Qty = 5,00`, but the product stands at the start of the same table row. The check looks only at the quote.
- A participant that is no specific named thing, such as a product description, makes the whole fact unusable.
- `VAT 10%` is read as an amount in a currency called VAT, and `5399 and` as a number with the unit "and".
- Section headings are not part of the chunk text. In 24 of 24 test invoices the seller stands only in a heading, so no fact can quote it.

## What Changes

- When a quote does not hold everything a fact states, code extends it to its own table row, line or form block. It does so only when exactly one such place holds all of it.
- A participant that is not admitted as a named thing stays in the fact as words, without a link to an entity. The fact is accepted when its quote holds those words.
- Only real currency codes and known units count as currency or unit. A percent sign always means percent.
- The chunker gets the option `contextualize`, which puts the section headings into the chunk text, so they can be quoted, embedded and searched.

No model call is added and no prompt changes.

## Capabilities

### New Capabilities

- `backend/kg-fact-support`: How code decides that the source supports a proposed fact: extended quotes, participants kept as words, currency and unit reading, and headings in the chunk text.

### Modified Capabilities

- None in the merged spec tree. The change builds on the pending `backend/kg-extract-operator` and delivers the local part of `contextualize` from the pending `add-docling-chunker-upgrades`.

## Non-goals

- A new prompt, a second model pass, or a model that judges facts. Each needs its own measurement on the same proposals before it can be added.
- Resolving "the Company" or "she" to a name, structured time ranges, or links between documents.
- The other options of `add-docling-chunker-upgrades`, and `contextualize` for Docling Serve.
- Frontend work, REST routes, new Arrow columns, or a change of the stored graph.

## Impact

**Layer: backend-only.** Affected code: fact building and value checks of `kg_extract`, and the chunker operator with its metadata and validation. Output columns and the attribute envelope stay the same. More facts are accepted, so a library gets the better graph only after its flow runs again. With `contextualize` the chunk text changes, so vectors and graph must come from the same run.
