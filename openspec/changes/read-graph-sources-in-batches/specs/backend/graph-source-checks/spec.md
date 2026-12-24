# Spec Delta

## ADDED Requirements

### Requirement: Source chunks are proved together

A graph read SHALL prove the chunks of all mentions of a name together, the chunks of its support links together, and the chunks of its matching aliases together. The number of storage queries for one document set SHALL depend on the number of document batches and SHALL NOT grow with the number of chunks. When neither the deadline nor the record budget ends, the result SHALL be the same as proving each chunk alone.

#### Scenario: Name in many documents
- **WHEN** a graph read resolves a name that 150 documents of one set mention
- **THEN** the chunks are proved with the storage queries of two document batches, not with queries for each chunk

#### Scenario: Several chunks of one document
- **WHEN** a read needs three chunks of the same document
- **THEN** the content of that document is read once and each chunk is compared with its own graph text

#### Scenario: Same document in two sets
- **WHEN** two sets of the library hold a document and only one attachment has the text of the graph chunk
- **THEN** the chunk is proved for that set alone

### Requirement: Access rules hold for every document of a batch

For each document the reader SHALL check the revision and the current `allowed_users` before it selects chunk content, and SHALL check the row that carries the content again. Content of a refused document SHALL NOT be selected. A chunk SHALL be proved only when its attachment text equals its graph text.

#### Scenario: One refused document
- **WHEN** a batch holds a document whose current `allowed_users` does not list the caller
- **THEN** no chunk content of that document is selected, its chunks stay unproved, and the chunks of the other documents are proved

#### Scenario: Permission removed between the two checks
- **WHEN** the caller loses access after the first check and before the content is read
- **THEN** the content of that document is discarded

#### Scenario: Attachment text differs
- **WHEN** the attachment holds another text at the sequence of a graph chunk
- **THEN** that chunk is not proved and the read reports `source_unavailable`

### Requirement: One bad document does not spoil a batch

A document with malformed chunks, an unreadable chunk file, a malformed access list or more than one row SHALL stay unproved. The other documents of the batch SHALL still be proved. When the set cannot be read or the deadline is reached, the set SHALL prove no chunk of the batch.

#### Scenario: Malformed chunks
- **WHEN** one document of a batch has malformed chunks
- **THEN** only the chunks of that document stay unproved

#### Scenario: Deadline during a batch
- **WHEN** the deadline ends while a batch is read
- **THEN** the read keeps no chunk of that batch, not even one that another set already proved, and reports `deadline`

### Requirement: Batches keep the record budget

Each graph chunk row that is read SHALL be charged once to the record budget. Both chunks of a support link are read together, so the second one is charged even when the first one is not proved. When the budget ends inside a batch, the read SHALL report `candidate_limit`.

#### Scenario: Budget ends inside a batch
- **WHEN** a batch needs 150 graph chunks and the budget has 100 records left
- **THEN** at most 100 records are charged and the read reports `candidate_limit`

### Requirement: The record budget fits the largest library

One graph read SHALL be able to fetch 50,000 graph records. The deadline of the read SHALL stay unchanged. A read that needs more records SHALL stop and report `candidate_limit`.

#### Scenario: One entity of a large library
- **WHEN** the library holds more than 1,000 entities and a caller asks for the facts of one of them
- **THEN** the read returns the facts and is not marked incomplete

### Requirement: Evidence of an answer is proved together

The source chunks of all facts prepared for one result SHALL be read together for each document set. Each evidence entry SHALL still be compared with the attachment text on its own.

#### Scenario: Facts from many documents
- **WHEN** a result holds facts from three documents of one set
- **THEN** their chunks are read with one batch read

#### Scenario: Two texts for one chunk
- **WHEN** two facts name the same chunk and only one of them holds the text of the attachment
- **THEN** only that fact is delivered

### Requirement: The last check covers all delivered facts

Before delivery, the check SHALL give each read its own deadline and record budget, within the time the run has left. When a read of facts stops at a limit and returned at least one fact, the check SHALL read the missing facts again. A fact that changed, or that is not confirmed in this time, SHALL count as lost. When the time ends before all evidence is confirmed, the reason SHALL be `deadline`.

#### Scenario: More facts than one read returns
- **WHEN** a run delivered 40 facts and one read returns only 15 before it stops at a limit
- **THEN** the check reads the other facts with new limits, and an unchanged answer is delivered

#### Scenario: Read without progress
- **WHEN** a read stops at a limit and returns none of the missing facts
- **THEN** the check ends for these facts and they count as lost

#### Scenario: Time for the answer
- **WHEN** the check runs before the answer is generated
- **THEN** it may take at most half of the time the run has left

#### Scenario: Changed fact
- **WHEN** a delivered fact changed since the model saw it
- **THEN** the generated answer is not delivered
