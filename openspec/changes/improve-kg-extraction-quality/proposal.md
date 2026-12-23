# Proposal

## Why

The extractor finds many true facts and then rejects them. In one library of 20 invoices it rejected 208 of 516 facts, and the rejected ones are mostly the useful ones. "Palmer Ltd has Tax Id 924-71-1106" was rejected, while "Tax Id is 924-71-1106" was kept. A reader of the graph then finds values without knowing whose they are.

The causes are few:

- The model quotes `Qty = 5,00`, but the product stands at the start of the same table row. The check looks only at the quote.
- A participant that is no specific named thing, such as a product description, makes the whole fact unusable.
- `VAT 10%` is read as an amount in a currency called VAT, and `5399 and` as a number with the unit "and".

Accepting everything would be wrong. Of seven rejected tax numbers one was given to the wrong party. The text alone does not show it, because it mixes two columns of the page, but the positions on the page do.

## What Changes

- When a quote holds every value of a fact but not the name, code extends it to its own table row, sentence or form block. It does so only when exactly one such place names what the fact is about.
- In a form, code follows the column on the page, so the text of the column beside it never counts.
- A participant that is a description stays in the fact as words, without a link to an entity. Pronouns and empty fields still flag the fact.
- A quote that joins the end of one table row with the start of the next supports nothing.
- Only real currency codes count as currency, a percent sign always means percent, and a word of the sentence is no longer read as a unit.

No model call is added and no prompt changes.

## Capabilities

### New Capabilities

- `backend/kg-fact-support`: How code decides that the source supports a proposed fact: extended quotes, participants kept as words, and the reading of currencies and units.

### Modified Capabilities

- None in the merged spec tree. The change builds on the pending `backend/kg-extract-operator` and replaces parts of it. The design lists them.

## Non-goals

- A new prompt, a second model pass, or a model that judges facts. Each needs its own measurement first.
- Section headings inside the chunk text. The pending `add-docling-chunker-upgrades` owns that option.
- Resolving "the Company" or "she" to a name, structured time ranges, or links between documents.
- Frontend work, REST routes, new Arrow columns, or a change of the stored graph.

## Impact

**Layer: backend-only.** Affected code: fact building and value checks of `kg_extract`. Output columns and the attribute envelope stay the same. A library gets the better graph only after its flow runs again.
