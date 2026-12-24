# Tasks

## 1. Prove chunks together

- [x] 1.1 [backend] (1 h) Add `read_authorized_chunks` to the source chunk port and the DuckDB reader; test a refused document, a permission removed between the checks, malformed chunks, a duplicate row, several chunks of one document, the deadline and the number of queries
- [x] 1.2 [backend] (1 h) Add `prove_chunks` to the verifier port and the chunk binding; test an unknown access state, another revision, a different text and a set that cannot be read
- [x] 1.3 [backend] (1 h) Load chunks together in the Neo4j reader; run its tests with a real Neo4j
- [x] 1.4 [backend] (1 h) Load chunks together in the DuckDB graph reader; run the same cases against both stores

## 2. Let reads finish

- [x] 2.1 [backend] (1 h) Raise the record budget to 50,000; test one entity of a library with more than 1,000 entities on both stores
- [x] 2.2 [backend] (1 h) Prepare evidence with the batch proof; test the number of reads and a fact with another text for the same chunk
- [x] 2.3 [backend] (2 h) Give each read of the last check its own limits and continue with missing facts; test a spent budget, a spent deadline, a read without progress and a changed fact

## 3. Verify

- [x] 3.1 [backend] (1 h) Run the unit and integration tests of graph, retrieval and document sets
- [x] 3.2 [backend] (1 h) Measure the same searches before and after on the library of 190 documents, and ask the same 22 questions again
- [x] 3.3 [backend] (1 h) Run `openspec validate read-graph-sources-in-batches --strict` and pre-commit on the changed range
