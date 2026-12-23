# Spec Delta

## Purpose

Defines how code decides that the text of a chunk supports a proposed fact, so that true facts are kept and unsupported ones stay out.

## ADDED Requirements

### Requirement: A short quote is extended to the place that names its subject
When a located quote holds every value of a fact but lacks one of its participants, code SHALL look for the smallest place around the quote that holds them all: first its table row, then its sentence, then its form block. When exactly one place fits, its text SHALL become the quote, with exact offsets. Otherwise the quote SHALL stay as it is and the fact SHALL be flagged with `role_not_in_quote`.

#### Scenario: Product in the same table row
- **WHEN** a row reads `1., Description = Wine Rack. 1., Qty = 5,00` and a fact states that Wine Rack has quantity 5,00 with the quote `Qty = 5,00`
- **THEN** the fact is accepted, and its quote is the text of the whole row

#### Scenario: Same words in several rows
- **WHEN** the quote `Qty = 2,00` occurs in three rows and only the second row names the product of the fact
- **THEN** the quote is extended to the second row

#### Scenario: Two places fit
- **WHEN** two rows both hold the quote and name the product
- **THEN** the quote is not extended, and the fact is flagged with `role_not_in_quote`

### Requirement: An extension never supplies a value
A quote SHALL be extended only when it already holds every number and date of the fact. Numbers that are part of a participant's name are exempt. A quote inside a table SHALL be extended only to its own row, SHALL lie completely inside it, and SHALL NOT be extended when the statement names a column of that row that the quote leaves out. A quote that starts or ends inside a word or number SHALL NOT be extended.

#### Scenario: Value of another row
- **WHEN** a fact gives a product the net price that stands in the row of another product
- **THEN** the fact stays flagged

#### Scenario: Another value of the same row
- **WHEN** a fact states a net price of 120 with the quote `Net price = 100`, and 120 is the gross price in the same row
- **THEN** the quote is not extended, and the fact stays flagged

#### Scenario: Value of another column
- **WHEN** a fact states that Wine Rack has a net price of 5,00 with the quote `Qty = 5,00`, and the row has a column `Net price`
- **THEN** the quote is not extended, and the fact stays flagged

#### Scenario: Half a number
- **WHEN** the quote is `Qty = 3` and the text reads `Qty = 30`
- **THEN** the quote is not extended

#### Scenario: Number in the name
- **WHEN** the product is called `60 Inch Table` and the quote is `Qty = 2,00`
- **THEN** the missing 60 does not prevent the extension to the row, and 60 does not support a quantity of 60 either

### Requirement: Parts of two table rows are no support
A fact proposed by a model SHALL be flagged with `quote_joins_row_parts` when its quote holds parts of two or more table rows and none of them completely. A quote that holds at least one complete row SHALL NOT be flagged for this reason. Rows that are cut by the end of a chunk SHALL be told apart by their column names, which start over with each row.

#### Scenario: End of one row and start of the next
- **WHEN** a quote runs from the quantity of row 6 to the description of row 7, and the fact gives that quantity to the product of row 7
- **THEN** the fact is flagged with `quote_joins_row_parts`

#### Scenario: Row cut by the end of a chunk
- **WHEN** a chunk begins in the middle of a row, and a quote runs from that row into the next one
- **THEN** the fact is flagged with `quote_joins_row_parts`

#### Scenario: Complete rows
- **WHEN** a quote holds two complete rows of a table
- **THEN** it is checked like any other quote

### Requirement: The number of a table row is no amount
In a quote, a number that labels a table row, as in `3., Qty = 1,00`, SHALL support only a number that is written with the same digits. It SHALL NOT support an amount of the same value.

#### Scenario: Row number and quantity
- **WHEN** a fact states a quantity of `3,00` and its quote is `3., Qty = 1,00`
- **THEN** the fact is flagged with `value_not_in_quote`

#### Scenario: Reference to the row
- **WHEN** a fact speaks of `item 3` and its quote starts with `3., `
- **THEN** the number passes

### Requirement: A form block follows its column on the page
A form block SHALL start from a quoted element of a native region and SHALL take in only elements above it in the same column of the same page. Text of another column SHALL NOT count as support. When any element of the chunk has no usable position, the reading order SHALL decide for all of them. A sentence or a form block SHALL NOT be used when the sentence, or any part of the column in that chunk, names an admitted entity that is not part of the fact.

#### Scenario: Two columns
- **WHEN** the seller stands on the left, the client on the right, and a tax number below the seller, and the chunk text lists seller, client and number in this order
- **THEN** a fact that gives the number to the seller is accepted, and a fact that gives it to the client stays flagged

#### Scenario: Position missing
- **WHEN** one party has no position on the page and another party stands above the number
- **THEN** no column is trusted, and the fact stays flagged

#### Scenario: Two parties in one column
- **WHEN** one column holds the names of two admitted parties, above or below the number
- **THEN** a fact that gives the number to one of them stays flagged

### Requirement: Participants may stay words
A participant whose name was dropped with the reason `label` or `value` SHALL stay in the fact as a literal under its role, without an entity link, and SHALL be listed under `rejected_roles`. This alone SHALL NOT flag the fact. A participant dropped as `reference` or `blank`, or whose name has no located quote, SHALL flag the fact with `unresolved_role`. The rules for presence in the quote and for order SHALL apply to words as they do to entities.

#### Scenario: Product description
- **WHEN** a fact has the role `product` with the words `White area rug`, the name was dropped as `label`, and the quote holds these words
- **THEN** the fact is accepted with the literal `product` and no entity link

#### Scenario: Pronoun
- **WHEN** a participant is `it` and was dropped as `reference`
- **THEN** the fact is flagged with `unresolved_role`

#### Scenario: Swapped participants
- **WHEN** the text says that Acme pays the buyer, and a fact states that the buyer pays Acme, with `the buyer` kept as words
- **THEN** the fact is flagged with `role_order_unsupported`

### Requirement: Currency and unit are read strictly
Three capital letters next to a number SHALL count as a currency only when they are a current or former ISO 4217 code. A percent sign after a number SHALL make it a percentage, whatever stands before it. Any other word of up to three letters after a number SHALL be compared with the word beside the quoted number. When the quoted number has none, only a known unit symbol SHALL flag the fact.

#### Scenario: Label before a percentage
- **WHEN** a fact states `VAT 10%` and its quote holds `VAT [%] = 10%`
- **THEN** the value check passes

#### Scenario: Word of the sentence
- **WHEN** a fact states `Tax Id 5399 and IBAN GB71` and its quote holds both on separate lines
- **THEN** `and` does not flag the fact

#### Scenario: Different currency or unit
- **WHEN** a fact states `USD 50` and its quote `EUR 50`, or `5 kg` and `5 g`, or `5 pcs` and `5 box`
- **THEN** the fact is flagged with `value_not_in_quote`

#### Scenario: Known unit without support
- **WHEN** a fact states `5 kg` and its quote holds only `5`
- **THEN** the fact is flagged with `value_uncheckable`
