## ADDED Requirements

### Requirement: A passage names its document

Each passage of `vector_search` SHALL carry the name of its document in `document_name` when the data card of the document set maps the document name to a column of the vector store. The name SHALL come from the same row as the passage. When there is no such mapping, or the row has no name, the passage SHALL have no `document_name`, and the search SHALL NOT ask the store for the column.

#### Scenario: Two companies report revenue

- **WHEN** a passage gives a revenue and does not name the company
- **THEN** the agent sees the name of the document that the passage comes from

#### Scenario: Store without a name column

- **WHEN** the data card maps no column for the document name
- **THEN** the search returns the same passages as before, without `document_name`

### Requirement: The agent checks whose passage it is

The instructions of the agent SHALL say that a value of a passage counts for a company, person or period only when the passage or its document name shows that it belongs there.

#### Scenario: Instructions

- **WHEN** the agent starts a run
- **THEN** its instructions hold this rule
