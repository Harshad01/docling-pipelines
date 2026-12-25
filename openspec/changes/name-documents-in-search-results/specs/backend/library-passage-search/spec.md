## ADDED Requirements

### Requirement: A passage names its document

Each passage of `vector_search` SHALL carry the name of its document in `document_name` when the data card of the document set maps the document name to a column of the vector store. The name SHALL come from the same row as the passage. When there is no such mapping, or the row has no name, the passage SHALL have no `document_name`, and the search SHALL NOT ask the store for the column.

#### Scenario: Two companies report revenue

- **WHEN** a passage gives a revenue and does not name the company
- **THEN** the agent sees the name of the document that the passage comes from

#### Scenario: Store without a name column

- **WHEN** the data card maps no column for the document name
- **THEN** the search returns the same passages as before, without `document_name`

#### Scenario: Collection without the mapped column

- **WHEN** the data card maps a name column that the Milvus collection does not have
- **THEN** the search returns its passages without `document_name`

### Requirement: A name never costs a passage

A name longer than 100 characters SHALL be cut. When the only passage of a result does not fit with its name, the name SHALL be left out. When the look at the Milvus collection fails, the search SHALL go on without names.

#### Scenario: Only passage does not fit with its name

- **WHEN** a result has one passage that fits the size limit only without its name
- **THEN** the passage is delivered without `document_name`

### Requirement: The agent checks whose passage it is

The instructions of the agent SHALL tell it to check, before it uses a value for a company, person or period, that the value belongs there. The passage, its document name or another passage of the same document can show this. When the name and the text of a document disagree, the text SHALL count.

#### Scenario: Instructions

- **WHEN** the agent starts a run
- **THEN** its instructions hold this rule
