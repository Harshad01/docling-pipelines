# Design

## Context

The agent has two ways into the documents. `vector_search` finds passages by meaning. The five graph tools read facts, but the first step must be an entity name, a document ID or a fact ID. Extraction writes many facts without an entity, because "The due date is 7 May" names nobody. These facts are stored, checked and citable, and no search reaches them.

In a test with 64 questions the agent had both a passage search and a separate fact search. It used the passage search 266 times and the fact search 31 times.

## What was measured

The searches that the agent really made in that test were replayed. A search counts as a hit when a returned text holds the expected answer. All variants had the same total size.

| Question set | Graph | Passages only | Passages + 6 facts by words | Passages + 6 facts by words and meaning |
|---|---|---|---|---|
| Answer spread over an invoice and its contract | current extraction | 45% | 63% | 53% |
| Answer spread over an invoice and its contract | trial extraction | 45% | 56% | 58% |
| Answer in one document, mixed document types | current extraction | 92% | 93% | 93% |
| Answer in one document, mixed document types | trial extraction | 90% | 91% | 91% |

The multi-document set is small (73 searches of 7 questions), so the numbers show a direction, not an exact gain. Whole words did as well as variants with word stems or a length penalty.

## Goals / Non-Goals

**Goals:** any accepted fact can be found by what it says; one search covers both sources; simple questions stay as good as before; existing graphs work without a new flow run.

**Non-Goals:** as in the proposal.

## Decisions

### 1. Extend `vector_search`, add no tool

A sixth graph tool would have to be chosen by the model, and the test shows that it rarely is. Published comparisons point the same way: an agent with an extra graph tool did worse than the agent without it, while graph facts delivered next to documents helped. The name `vector_search` stays because prompts, traces and the frontend know it.

### 2. Words, not vectors

Next to the passages, a search by meaning added nothing that lasted across both graphs. The passages already cover paraphrases. Vectors would need a new column in both stores, an embedding call per search and a new flow run.

### 3. Match in the store, on the stored text

Both stores can match a regular expression, so the query needs no new column. Each word becomes one escaped pattern: the word with a non-word character or the end of the text on both sides. A pair of characters from a script without spaces has no such border. DuckDB and Neo4j read patterns with different engines, so the pattern names its character classes, and both compare lower-case text. In Neo4j a pattern is slow, so a plain text comparison decides first and the pattern only when that is not enough. The word splitting, the weights and the order are plain functions in the graph domain that both readers share. Only the pattern matching runs in the store.

A search makes two statements inside one read transaction. The first counts the visible facts and how many of them hold each word. The second ranks with those weights and returns the best rows. Counts are taken over visible facts only, so a hidden document cannot show through the order.

The weight of a word is `ln(1 + (N - n + 0.5) / (n + 0.5))`, with `N` visible facts and `n` facts that hold the word. It is close to zero for a word that nearly every fact holds, so no list of stop words is needed and the search works in any language.

Alternatives considered:
- *A full-text index.* DuckDB and Neo4j have different ones with different word rules, and both need a write step.
- *Search in the passage store.* A second copy of the facts would have its own life cycle and could not follow a document replacement in one step.

### 4. The quote is searched instead of the literal values

Numbers and dates of an accepted fact are checked against its quote, so the quote covers them. Another literal value, such as a normalized currency code, may differ from the quote and is then found only through the words of the statement. `attributes_json` is not searched because it also holds diagnostics with rejected values, and Neo4j cannot read inside that JSON text.

### 5. Layers

- **Domain** (`core/operators/graph/domain/`): the word rules, and one method on `GraphReadPort`: `search_facts(graph_id, scope, query, document_id, limit, verifier, deadline, budget)`.
- **Adapters:** the DuckDB and Neo4j readers add the two statements and hand the rows to their existing fact readers, which prove the source and project the entity IDs. The OpenSearch and Milvus searches get the document filter next to the access filter.
- **Application:** the passage search passes the document ID through.
- **Agent:** the graph extension already wraps `describe_library`. It wraps `vector_search` in the same way and calls the graph call executor, which records the facts for the checks before delivery.

A library without a graph runs the plain tool.

### 6. Facts are wrapped, and small

Facts come as `{"fact": {...}}` after the passages. The wrapper keeps them apart from passages for the vector results and the citation check: a document of a passage is citable at once, a document of a fact only after the last check.

A fact carries statement, predicate, roles, literals, time and quotes. It leaves out the source chunk, which can be 1,700 characters long, and the diagnostics. `graph_evidence` of the response still has the full fact.

### 7. Document filter

OpenSearch stores the ID as analyzed text with a `keyword` field in indexes made by the pipeline, and as `keyword` in others. The adapter asks the index which of the two it has and filters on that field, because OpenSearch rejects a filter on a missing field inside a vector search. Filtering on the analyzed text would let passages of `report-1-annex` take the places of `report-1`. The adapter drops hits whose ID is not exactly the requested one. Milvus gets the ID as a quoted value in its filter expression. Both filters are applied inside the search, together with the access filter.

## Measured result

The same agent, model, graph, questions and limits, once without and once with this change. A model compared each answer with the expected one.

| Questions | Right | Wrong | No answer |
|---|---|---|---|
| 24 about one document, before | 12 | 11 | 1 |
| 24 about one document, after | 18 | 4 | 2 |
| 16 across several documents, before | 1 | 6 | 9 |
| 16 across several documents, after | 3 | 6 | 7 |

The time per question stayed the same. The gain has two parts that were not measured apart: the document filter and the facts. The sample is small, so it shows the direction and not an exact rate.

Most questions across documents still fail. All three right answers come from the seven that follow one reference from an invoice to its contract. Nine of the 16 ask for the highest unpaid total of two vendors, and a search that returns the best matches cannot add up all invoices. Such questions need a query over all rows.

A higher limit for the total text of a request (60,000 instead of 30,000 characters) was tried on 24 of these questions and gave no more right answers, so the default stays.

## Risks / Trade-offs

- **The words of the question differ from the words of the fact.** The passages cover this. The agent can also search again with other words.
- **A pattern search reads every visible fact.** Measured with 100,000 facts and a query of 16 words, of which most occur in nearly every fact: 0.6 seconds in DuckDB and 2.0 to 2.5 seconds in a small Neo4j. A search may get only half of the five seconds of a call, so this is the practical limit for Neo4j. Past that size a full-text index is the next step. When the time runs out, the passages are still returned.
- **An index with the ID only as analyzed text.** The pipeline makes no such index. A search for one document finds nothing there when the ID has several parts.
- **Facts take a quarter of the result.** In the measurement, 6,000 characters of passages found as much as 8,000.
- **A wrong fact is now shown more often.** It always comes with its quote, and `improve-kg-extraction-quality` lowers the number of wrong facts.
