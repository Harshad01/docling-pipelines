# Design

## Context

`kg_extract` lets a model propose facts and then checks them in code: the quote must be in the chunk, the names must be in the quote, and every number and date must be in the quote. A fact that fails is kept with a reason but is not used.

The 208 rejected facts of 20 invoices carry these reasons (a fact can have several): value not in the quote 92, participant not admitted 83, value not checkable 75, name not in the quote 70, quote not found 17. Reading them shows that the statements are mostly right and that the quote is too short or the check misreads the text.

## Goals / Non-Goals

**Goals:** keep true facts that are rejected today, for any document type; let no wrong value through that is caught today; add no model call.

**Non-Goals:** as in the proposal.

## Decisions

### 1. Extend the quote in code, not with the prompt

The prompt already asks for the shortest text that holds everything the fact states. The model often quotes only the cell. A repair with a second call costs time and can bring new errors. Code can do it exactly, because the place is known from the document structure.

Places are tried from small to large:

1. **Table row.** `propose_structure` already finds the span of each native row in the chunk text. These spans are reused.
2. **Line.** A paragraph, list item or heading is one line of the chunk text.
3. **Form block.** The span from the first to the last element of a native region.

For a line or block the quote grows only as far as needed, from the first to the last name or value of the fact. If the quoted words occur several times in the chunk, every occurrence is considered, and only one result may fit.

### 2. Who else is named

A form block often holds more than one party. If the added text names another admitted entity, code cannot know whose value it is, and the fact stays flagged. Cells of one row belong together, so the rule does not apply there.

### 3. Participants as words

A product description or "the buyer" is rightly not an entity: linking it would join unrelated documents. But the fact about it is still true. The words already move to `literals` today, and only the flag goes away. The quote must hold the words, which was not checked before.

### 4. Currency and units from closed lists

Currency codes come from the locale data that the value check already uses. Units are a short list of symbols for length, area, volume, weight, time, energy and data. A unit that is not in the list is treated like any other word of the statement, so it is no longer checked. A wrong unit from the list is still caught.

### 5. Headings through the chunker

A quote must have offsets in the stored chunk text, because the reader proves every fact against it. Letting the model quote a heading that is not in the text would break this proof. With `contextualize` the heading is part of the text, and vector search gets it too. The default stays off, so existing flows do not change.

## Risks / Trade-offs

- **Wrong value from the same row.** A fact that gives the net price as the gross price can pass, because both are in the row. This is so today when the model quotes the whole row. A task measures it with planted errors.
- **Longer quotes.** A row can be a few hundred characters. The full chunk is larger, and retrieval already limits facts to a share of the result.
- **More facts, more noise.** The gate is measured on the accepted facts that are new, judged against the source.

## Migration

No stored format changes. A library gets the better graph when its flow runs again. With `contextualize: true` the whole flow must run, because the chunk texts change.
