# Spec Delta

## Purpose

Defines how extraction records who issued a document when the document shows it only by its letterhead, so that a reader of the graph can go from a company or person to its documents.

## ADDED Requirements

### Requirement: The issuer of a document is a fact
Extraction SHALL ask the model for a separate fact when the letterhead of a document says who issued it. That name SHALL be the only participant of the fact. The rule SHALL be the same for every document type, model and provider, and SHALL NOT depend on words such as "seller" in the text.

#### Scenario: Name without a label
- **WHEN** an invoice starts with "Orchard Lane Ltd", then "Invoice number: 4471", and no line calls the company a seller
- **THEN** an accepted fact links Orchard Lane Ltd to the invoice 4471

#### Scenario: Another name stands in between
- **WHEN** the line "Bill to: M. Reyes" stands between the name at the head and the invoice number
- **THEN** the fact names only Orchard Lane Ltd as participant and is accepted

#### Scenario: Document without an issuer
- **WHEN** an article about a university names it in its first sentence
- **THEN** no fact says that the university issued the article

### Requirement: The issuer does not spread to other facts
Extraction SHALL ask the model to leave the issuer out of the other facts of the document, unless the quote of such a fact holds the name.

#### Scenario: Due date of an invoice
- **WHEN** the quote of a fact is "Due date: 2025-08-15"
- **THEN** the fact gives the due date without naming the issuer as participant

### Requirement: Checks stay as strict as before
An issuer fact SHALL pass the same checks of quotes, names, order and values as any other fact. Code SHALL NOT create an issuer fact that the model did not propose, and SHALL NOT demand a fact for every named thing.

#### Scenario: Issuer that is not in the quote
- **WHEN** the model proposes an issuer fact whose quote does not hold the name
- **THEN** the fact is flagged with `role_not_in_quote`

#### Scenario: Signature block of a contract
- **WHEN** a contract names its parties in the text and above the lines for the signatures
- **THEN** the prompt tells the model that these names are no letterhead

#### Scenario: Named thing without a statement
- **WHEN** a contract lists company names without saying anything about them
- **THEN** the names stay entities without a fact
