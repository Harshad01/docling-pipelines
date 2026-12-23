# Tasks

## 1. Find facts by words

- [ ] 1.1 [backend] (1 h) Add the word rules to the graph domain: splitting, identifiers, scripts without spaces, 16 words at most, patterns and weights; verify with unit tests for every scenario of "Facts are found by whole words"
- [ ] 1.2 [backend] (2 h) Add `search_facts` to the graph read port and the DuckDB reader; test access, revision, flagged facts, diagnostics, document limit, order and record budget
- [ ] 1.3 [backend] (2 h) Add it to the Neo4j reader; run the same cases against both stores in the parity tests, with a real Neo4j

## 2. Limit a search to one document

- [ ] 2.1 [backend] (1 h) Add the document filter to the passage search port and the OpenSearch and Milvus adapters; test the request bodies, similar IDs and an ID with quotes
- [ ] 2.2 [backend] (1 h) Add `document_id` to `vector_search`; test blank IDs, a hidden document and a missing one

## 3. One search for the agent

- [ ] 3.1 [backend] (1 h) Run a fact search through the graph call executor, with the current scope, source proof and a coverage entry; test a removed set and a store that fails
- [ ] 3.2 [backend] (2 h) Add the facts to `vector_search` in the graph extension, with their share of time and size; test long passages, a very long fact, several graphs, text outside ASCII and a failure of either part
- [ ] 3.3 [backend] (1 h) Keep the facts out of the vector results and out of the citable documents until the last check; test a revoked document and a citation that only a fact supports
- [ ] 3.4 [backend] (1 h) Allow `search_facts` in the coverage of the result route; update the prompts and the graph tools guide

## 4. Verify

- [ ] 4.1 [backend] (1 h) Run the unit and integration tests of graph, retrieval and the agent route
- [ ] 4.2 [backend] (1 h) Measure a search over 100,000 facts in both stores
- [ ] 4.3 [backend] (2 h) Compare the agent before and after on the same graph, questions, model and limits, with separate numbers for multi-document and simple questions. Multi-document answers must improve and simple ones must not get worse
- [ ] 4.4 [backend] (1 h) Run `openspec validate add-graph-fact-search --strict` and pre-commit on the changed range
