# Proposal

## Why

Many invoices print their seller only as a name at the top. No line says "Seller:". The extractor finds the company, but often writes no fact about it, because its prompt rightly says that two names near each other are no fact. In a library of 150 invoices, 61 had no accepted fact with their seller. A question such as "which invoices did this company send?" then misses them in the graph.

The same holds for letters, receipts, certificates and reports. Who issued them is shown by the letterhead, not by a sentence. Only invoices were measured for this.

## What Changes

- The extraction prompt says that a letterhead is a statement: the company, person or organisation in it issued the document. The model writes one separate fact for this.
- The prompt also says that the other facts of the document leave this name out, unless their own quote holds it.
- The extraction prompt gets version 3. The run metadata shows it.

No model call is added. The checks of quotes, names, order and values stay as they are, and code never adds an issuer by itself.

## Capabilities

### New Capabilities

- `backend/kg-document-issuer`: How extraction records who issued a document when only its letterhead shows it.

### Modified Capabilities

- None in the merged spec tree. The change builds on the pending `backend/kg-extract-operator` and `backend/kg-model-answers`.

## Non-goals

- A fact for every named thing. Lists of names, addresses and section numbers often say nothing.
- Who signed a document. An empty signature block looks almost the same as a signed one.
- Joining different spellings of one company, or a link from an invoice to its contract.
- Frontend work, REST routes, new Arrow columns, or a change of the stored graph.

## Impact

**Layer: backend-only.** Affected operator: `kg_extract`, only its extraction prompt. Flow settings stay the same. A library gets the new facts only after its flow runs again.
