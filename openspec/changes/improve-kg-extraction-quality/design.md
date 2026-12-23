# Design

## Context

`kg_extract` lets a model propose facts and then checks them in code: the quote must be in the chunk, the names must be in the quote, and every number and date must be in the quote. A fact that fails is kept with a reason but is not used.

The 208 rejected facts of 20 invoices carry these reasons (a fact can have several): value not in the quote 92, participant not admitted 83, value not checkable 75, name not in the quote 70, quote not found 17. Reading them shows that the statements are mostly right. The quote is too short, or the check misreads the text.

## Goals / Non-Goals

**Goals:** keep true facts that are rejected today, for any document type; let nothing wrong through that is caught today; add no model call.

**Non-Goals:** as in the proposal.

## Decisions

### 1. Extend the quote in code, not with the prompt

The prompt already asks for the shortest text that holds everything the fact states. The model often quotes only the cell. A second call costs time and can bring new errors. Code can do it exactly, because the place is known from the document structure.

Places are tried in this order, and only one may fit:

1. **Table row.** Code already finds the span of each native row for its own row facts. These spans are reused. A quote inside a table never goes further than its row.
2. **Sentence.** The sentence that holds the quote. A line break also ends a sentence.
3. **Form block.** The quoted element of a native region with the elements above it in its column.

If the quoted words occur several times in the chunk, every occurrence is tried.

### 2. Only names, never values

A value found further away can belong to something else: the gross price of the same row, or the fee of the opposite clause. So the quote must already hold every value, and the extension only adds who or what it is about. Numbers inside a name, such as `60 Inch Table`, are exempt because they come with the name.

A numbered table row starts with its number, as in `3., Qty = 1,00`. That number labels the row and must not support a quantity of `3,00`, so it only matches the same digits.

### 3. Forms follow the page

The text of a two-column form mixes both columns. In one invoice it reads seller, client, tax number, and the number belongs to the seller. Boxes of the native elements show which name stands above the number. The stored quote is still one piece of the chunk text and can include the other column, but only text of the own column counts as support. If the own column names another party, above or below, the owner is not clear and the fact stays flagged.

### 4. Participants as words

A product description or "the buyer" is rightly not an entity, because linking it would join unrelated documents. The fact about it is still true. The words already move to `literals` today, and only the flag goes away. A fact without any entity is found through its words and its document, not by walking from an entity.

### 5. Rows that a chunk border cuts

Code cannot place a table row that is split over two chunks. In one invoice the model then quoted the values of row 6 together with the product of row 7. Column names show the border: they start over with each row. A quote that passes such a border and holds no complete row supports nothing.

### 6. A name in the statement without a role stays unchecked

A stricter rule was tried: every entity that the statement names must be in the quote. In a report about one aircraft it rejected 12 true facts and no false one, because the aircraft is named once at the top. The rule was dropped.

### 7. Currency and units

Currency codes come from the locale data that the value check already uses. A short list of unit symbols says which missing unit makes a fact uncheckable. Any other short word is still compared when both numbers have one, so `5 pcs` does not match `5 box`.

## What this replaces in `add-kg-extract-operator`

- *Field-level Arrow payload* and *Source-backed payload references*: a participant that was not admitted flagged the fact in every case. Now this depends on why the name was dropped.
- *Role assignments are supported by the fact quote*: the quote is the extended one.
- *Identifiers and regional number formats*: a word that is no known unit no longer makes a value uncheckable.

*Structure facts use native relationships* stays as it is: code still proposes no pair from a region. It only checks a pair that the model proposed. *Quotes are checked against the producing chunk* stays too, because an extended quote is an exact span of the chunk.

## Risks / Trade-offs

- **Wrong value from the same row.** When the model itself quotes the whole row, a fact that gives the gross price as the net price passes. This is so today. It now also reaches rows that were rejected as a whole because of the wrong reading of `VAT 10%`.
- **Another name in the same quote.** When a quote names two participants, a fact that is about the wrong one passes unless the order gives it away. This is so today for entities and now also applies to participants that are words.
- **A second party that was not admitted.** Code can only see parties that the admission step kept. A missed party in the same column can make the wrong owner look clear.
- **Negation.** A sentence can say the opposite of the fact. The extension shows the reader the whole sentence, but code does not understand it.
- **Longer quotes.** A row can be a few hundred characters. Retrieval already limits facts to a share of the result.

## Measured result

The same recorded model answers went through the old and the new checks. Some chunks have no recorded answer: 5 of the 20 invoices' chunks, 3 of the 24 invoices' and 19 of the other documents'.

| Documents | Facts | Accepted before | Accepted now |
|---|---|---|---|
| 20 two-column invoices | 522 | 348 | 416 |
| 24 one-column invoices | 447 | 240 | 380 |
| 11 other document types | 511 | 302 | 336 |

No fact that was accepted before is lost.

**Newly accepted facts, judged blind by another model:** 149 facts, 138 true, 5 false (3.4%) and 6 unclear. Two of the five false facts joined two table rows. The rule for cut rows was added after that and rejects both. The other three are two sellers labeled as client and one pair of unrelated form cells. Of 57 facts that the old checks accepted too, 4 were false.

**Planted errors:** 9,259 wrong names and values were put into accepted facts. The old checks let 57 pass and the new ones 80. 26 pass only with the new checks. In these the model's own quote holds the wrong name or number, as described under the risks. The aim that nothing new passes is therefore not met.

**Still rejected:** 39 of 42 judged facts that stay rejected are true. The main causes are a full stop that the model adds to the end of a quote, and an invoice number that is in the statement but not in the quote. This needs its own change.

## Migration

No stored format changes. A library gets the better graph when its flow runs again.
