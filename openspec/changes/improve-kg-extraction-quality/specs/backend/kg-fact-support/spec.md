# Spec Delta

## Purpose

Defines how code decides that the text of a chunk supports a proposed fact, so that true facts are kept and unsupported ones stay out.

## ADDED Requirements

### Requirement: A short quote is extended to its own place
When a located quote lacks a name, number or date that the fact states, code SHALL look for the smallest place around the quote that holds all of them: its table row, its line, or its form block. When exactly one place fits, its text SHALL become the quote, with exact offsets. Otherwise the fact SHALL stay flagged as before. Code SHALL NOT join separate pieces of text, and a quote that already holds everything SHALL stay unchanged.

#### Scenario: Product in the same table row
- **WHEN** the text has the row `1., Description = Wine Rack. 1., Qty = 5,00.` and a fact states that Wine Rack has quantity 5,00 with the quote `Qty = 5,00`
- **THEN** the fact is accepted, and its quote is the text of the whole row

#### Scenario: Same words in several rows
- **WHEN** the quote `Qty = 2,00` occurs in three rows and only the second row names the product of the fact
- **THEN** the quote is extended to the second row

#### Scenario: Value of another row
- **WHEN** a fact gives a product the net price that stands in the row of another product
- **THEN** no place holds both, and the fact stays flagged

#### Scenario: Two places fit
- **WHEN** two rows both hold every name and value of the fact and the quote
- **THEN** the quote is not extended, and the fact stays flagged

#### Scenario: Quote is not in the text
- **WHEN** the quote does not occur in the chunk
- **THEN** it is not extended, and the fact stays flagged with `quote_not_found`

### Requirement: Extended lines and blocks name nobody else
A line or a form block SHALL be used only when the text that is added to the quote names no admitted entity that is not part of the fact. A form block is a native region of the document. A table row is exempt, because its cells belong together.

#### Scenario: Party block of a form
- **WHEN** a region holds the lines `Palmer Ltd`, an address and `Tax Id: 924-71-1106`, and a fact with the last line as quote gives that number to Palmer Ltd
- **THEN** the fact is accepted, and its quote runs from the name to the number

#### Scenario: Two parties in one block
- **WHEN** a region holds the names of two admitted parties before a tax number, and a fact gives the number to the first of them
- **THEN** the fact stays flagged

### Requirement: Participants may stay words
A participant whose name was judged to be no specific named thing SHALL stay in the fact as a literal under its role, without an entity link, and SHALL be listed under `rejected_roles`. This alone SHALL NOT flag the fact. The fact SHALL be flagged with `role_not_in_quote` when the quote does not hold the words. A participant whose check failed, or whose reference is broken, SHALL still flag the fact.

#### Scenario: Product description
- **WHEN** a fact has the role `product` with the words `White area rug`, the name was judged a description, and the quote holds these words
- **THEN** the fact is accepted with the literal `product` and no entity link

#### Scenario: Words missing in the quote
- **WHEN** the quote, also after the extension, does not hold the words of the participant
- **THEN** the fact is flagged with `role_not_in_quote`

#### Scenario: Check of the name failed
- **WHEN** the model call that judges the name failed
- **THEN** the fact is flagged with `admission_failed`

### Requirement: Currency and unit are read strictly
Three capital letters next to a number SHALL count as a currency only when they are a current or former ISO 4217 code. A percent sign after a number SHALL make it a percentage, whatever stands before it. Other letters after a number SHALL count as a unit only when they are a known unit of measure. All other words SHALL be ignored by the unit check.

#### Scenario: Label before a percentage
- **WHEN** a fact states `VAT 10%` and its quote holds `VAT [%] = 10%`
- **THEN** the value check passes

#### Scenario: Word after a number
- **WHEN** a fact states `Tax Id 905-82-5399 and IBAN GB71` and its quote holds both numbers on separate lines
- **THEN** the word `and` is not read as a unit, and the value check passes

#### Scenario: Different currency or unit
- **WHEN** a fact states `USD 50` and its quote `EUR 50`, or a fact states `5 kg` and its quote `5 g`
- **THEN** the fact is flagged with `value_not_in_quote`

### Requirement: Headings can be part of the chunk text
The `chunker` operator SHALL support the boolean option `contextualize`, default `false`, for local `docling_hybrid` chunking. When it is on, the text of each chunk SHALL be the contextualized text of the Docling chunker, which starts with the section headings. When it is off, the output SHALL be the same as before. Validation SHALL reject a value that is not a boolean, and `true` with another chunk type or with Docling Serve.

#### Scenario: Seller in a heading
- **WHEN** an invoice names its seller only in a section heading and is chunked with `contextualize: true`
- **THEN** the chunk text holds the name, and a fact can quote it

#### Scenario: Option left out
- **WHEN** a flow does not set `contextualize`
- **THEN** the chunks are the same as before the change

#### Scenario: Chunk type without headings
- **WHEN** a flow sets `contextualize: true` for simple chunking
- **THEN** validation reports an error that names the option
