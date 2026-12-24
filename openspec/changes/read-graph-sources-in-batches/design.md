# Design

## Context

A proof opens the attachment, reads its columns, reads the access row and reads the content row. Each of these queries opens the database file, which costs more than the query itself. Document cards and tables already use a batch read with the same double access check.

## Decisions

### 1. Add a batch read to the source chunk port

`SourceChunkReadPort.read_authorized_chunks` takes the wanted chunks of one set and returns the ones it could read. The DuckDB reader uses its existing batch read, 100 documents at a time. The port has a default that reads one chunk after another, so another store works without a change.

*Alternative:* keep one connection open. A proof then takes less time, but the time still grows with every mention.

*Alternative:* keep proofs between calls. A removed permission would then stay visible for some time.

### 2. Add a batch proof to the chunk binding

`prove_chunks` applies the rules of `prove_chunk` to many chunks of one set: known access state, granted revision, current row, equal text. A set that fails proves nothing, and the other sets are not affected.

### 3. Load before the loop

The readers keep their loops. Before a loop over mentions, aliases or support links they load all its chunks into the proof cache of the call. The loop then finds them there. A chunk that the graph does not return is left to the single read, because that read knows the exact reason.

### 4. Raise the record budget to 50,000

The budget protects memory, and the deadline protects time. With 1,000 records the budget ended reads that need little time. The largest read measured, one name in 150 documents and its facts, needed 9,920 records and 1.5 seconds. A library may hold 2,000 documents. At the measured 17 entities per document that is about 34,000 entities.

*Alternative:* store the hash of each entity to find it without a scan. This needs a change of the stored graph and a new flow run.

### 5. Give each read of the last check its own limits

The agent passes the seconds the check may take. The check starts a new deadline and a new budget for each read. When a read of facts stops at a limit, the next read asks only for the facts that are still missing. A read that finds nothing new ends the batch, so the check always ends.

The check before the answer call gets half of the time left, so the answer call keeps the rest. The check after it gets all the time left.

A fact that cannot be read in this time still counts as lost. Evidence that is not confirmed is never delivered.

### 6. Prepare evidence with the batch proof

The evidence assembly read the source of each fact alone. It now reads the chunks of all facts of a set together, and compares the text for each evidence entry.

## Risks

- One query now holds the chunks of up to 100 documents in memory. This is the same size as the table read.
- A storage query cannot be stopped while it runs. The deadline is checked before and after each query and between documents, as before.
