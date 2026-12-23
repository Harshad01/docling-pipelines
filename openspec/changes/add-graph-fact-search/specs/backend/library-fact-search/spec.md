# Spec Delta

## Purpose

Defines how one library search returns passages together with matching graph facts, how facts are found by words, and how a search is limited to one document.

## ADDED Requirements

### Requirement: One search returns passages and facts
When the run has at least one usable graph, `vector_search` SHALL return the passages first and then at most six facts that match the query. Without a usable graph it SHALL return passages only. The tool SHALL keep its name, and its description SHALL say that facts are included only when they are.

#### Scenario: Library with a graph
- **WHEN** the agent searches a library whose graph holds a fact with the words of the query
- **THEN** the result lists the passages and after them the fact, with its `graph_id`, `fact_id`, statement, predicate, roles, literal values, time and quoted evidence

#### Scenario: Library without a graph
- **WHEN** the agent searches a library that has no usable graph
- **THEN** the result holds passages only, no note about facts is added, and the description of the tool does not mention facts

#### Scenario: No fact matches
- **WHEN** no visible fact holds a word of the query
- **THEN** the passages are returned alone and the result is not marked incomplete because of it

### Requirement: Facts are found by whole words
A fact SHALL match when its statement, its predicate or a located quote holds a whole word of the query, ignoring case. An identifier or number that contains a digit SHALL be matched whole, with its inner punctuation, and no letter or digit may touch it in the text. Words of scripts written without spaces SHALL be matched by pairs of characters. Text of diagnostics, rejected values and flagged facts SHALL NOT be searched.

#### Scenario: Fact without an entity
- **WHEN** an accepted fact without any role states `The tax ID is 998-99-5253.` and the query is `998-99-5253`
- **THEN** the fact is returned

#### Scenario: Identifier inside a longer one
- **WHEN** the query is `INV-12` and the facts mention `INV-123` and `INV-12`
- **THEN** only the fact with `INV-12` matches on that identifier

#### Scenario: Part of an identifier
- **WHEN** the query is `2025/17` and a fact mentions `NW-2025/17`
- **THEN** the fact matches

#### Scenario: Word inside a longer word
- **WHEN** the query holds the word `art` and a fact mentions `party`
- **THEN** the fact does not match on that word

#### Scenario: Value only in diagnostics
- **WHEN** a value appears only in the diagnostics of an accepted fact, or only in a flagged fact
- **THEN** a search for that value returns neither

#### Scenario: Text without spaces
- **WHEN** the query and a statement share the Japanese word `契約` inside longer text
- **THEN** the fact matches

#### Scenario: Longer word without spaces
- **WHEN** the query is `契約書` and one statement holds `契約書` while another holds only `契約`
- **THEN** both match, and the statement with `契約書` comes first

#### Scenario: Characters with a special meaning
- **WHEN** the query holds characters such as `(`, `*`, `\` or `%`
- **THEN** they are treated as plain text and the search does not fail

### Requirement: Rare words rank first
Matching facts SHALL be ordered by the words they hold, where a word counts more the fewer visible facts hold it, and counts half when it appears only in a quote. Equal facts SHALL be ordered by shorter statement, then document ID, then fact ID. The DuckDB and Neo4j readers SHALL return the same facts in the same order for the same data.

#### Scenario: Rare and common word
- **WHEN** a query holds two words that most visible facts hold and an invoice number that one fact holds without those two words
- **THEN** the fact with the invoice number comes before the facts that hold both common words

#### Scenario: Same data in both stores
- **WHEN** the same documents are stored in a graph file and in Neo4j
- **THEN** the same query returns the same fact IDs in the same order

### Requirement: Search sees only what the caller may read
Facts SHALL be limited to accepted facts with a located quote, of completed documents that the caller may read at the served revision, before any fact is counted, ranked or cut. The source of a fact SHALL be proved before the fact is returned. Hidden documents SHALL change neither the facts, nor their order, nor the reasons of a result.

#### Scenario: Hidden document
- **WHEN** a document that the caller may not read holds the best match, or many facts with a word of the query
- **THEN** facts, order and reasons are the same as if that document did not exist

#### Scenario: Replaced document
- **WHEN** a document was replaced and the older revision held the match
- **THEN** the older fact is not returned, and a matching fact of the new revision is

#### Scenario: Best matches without a proved source
- **WHEN** the source of the 20 best matches cannot be proved and other facts match as well
- **THEN** the best of the other facts are returned, and the result is incomplete with `source_unavailable`

### Requirement: Search can be limited to one document
`vector_search` SHALL accept an optional `document_id`. The limit SHALL be applied inside the passage store and the graph before ranking. It SHALL only narrow what the caller may read. An unknown or hidden document SHALL give an empty result that does not tell which of the two it is.

#### Scenario: Passages of one document
- **WHEN** the agent searches with the `document_id` of a document whose best passage would not be among the best passages of the library
- **THEN** that passage is returned, and every passage and fact belongs to that document

#### Scenario: Hidden document
- **WHEN** the agent passes the ID of a document that the caller may not read
- **THEN** the result equals the result for an ID that does not exist

#### Scenario: Similar IDs
- **WHEN** the store holds the IDs `report-1` and `report-1-annex` and the search is limited to `report-1`
- **THEN** passages and facts of `report-1` are returned and none of `report-1-annex`

#### Scenario: Blank ID
- **WHEN** `document_id` is blank or longer than 256 characters
- **THEN** the call fails with `invalid_arguments` and nothing is searched

### Requirement: Passages survive a graph failure
The fact part of a search SHALL use at most half of the time that is left after the passages. When it fails or runs out of time, the passages SHALL still be returned, and the result SHALL be incomplete with the reason of the failure. A failure of the passage part SHALL NOT remove the facts.

#### Scenario: Graph does not answer
- **WHEN** the graph store is unreachable during a search
- **THEN** the passages are returned, the result is incomplete with `unavailable`, and the answer has status `partial`

#### Scenario: Passage store does not answer
- **WHEN** the passage store fails and the graph answers
- **THEN** the matching facts are returned and the result is incomplete

#### Scenario: Protected set in a store without an access filter
- **WHEN** the passages of a protected set are skipped because their store cannot filter by user
- **THEN** the facts that the caller may read are still returned, with or without `document_id`, and the skipped store is not searched

### Requirement: Facts do not crowd out passages
Facts SHALL take at most a quarter of the size of one tool result. Whole facts SHALL be left out until the rest fits, and the passages SHALL get all space that the facts do not use. A fact in a search result SHALL carry its quotes but not the full text of its source chunk. More matches than the search returns SHALL NOT make a result incomplete. Passages that are cut for space SHALL be marked with `output_limit`, as before.

#### Scenario: Long passages
- **WHEN** the passages alone would fill the whole result
- **THEN** the best passages and the best facts are both in the result, and the passages keep at least three quarters of the space

#### Scenario: Many matches
- **WHEN** 40 facts match the query
- **THEN** the best facts are returned and the result is not marked incomplete because of the others

#### Scenario: One very long fact
- **WHEN** the best fact alone is larger than the space for facts
- **THEN** it is left out, and the next facts that fit are returned

### Requirement: Search facts follow the evidence rules
A fact from the search SHALL be recorded and checked at the same points as a fact from a graph tool, the last time before the answer is delivered. It SHALL appear in `graph_evidence`, and every fact search SHALL appear in `graph_coverage` with the tool value `search_facts`, next to the names of the five graph tools. A document SHALL become citable through a fact only after the last check.

#### Scenario: Access lost after the search
- **WHEN** a fact was delivered by a search and its document is revoked before the answer is delivered
- **THEN** the generated answer is withheld as for facts of the graph tools, and the document cannot be cited

#### Scenario: Citation from a fact
- **WHEN** only a fact of a document was returned, no passage, and the answer cites the document
- **THEN** the citation is accepted while the fact still holds

#### Scenario: Fact left out for space
- **WHEN** a matching fact was read but left out of the result
- **THEN** it is not part of `graph_evidence`

### Requirement: Search is bounded
A search SHALL use at most 16 different words of the query and SHALL work within the record budget and the deadline of a graph call. Counting and ranking SHALL happen in the store, so the number of facts read does not grow with the graph.

#### Scenario: Long question
- **WHEN** a query holds 40 different words
- **THEN** the search uses 16 of them, identifiers first and then longer words before shorter ones

#### Scenario: Large graph
- **WHEN** a graph holds 100,000 visible facts
- **THEN** a search for a word that only one of them holds returns that fact within the deadline of a graph call and reads no more than 1,000 records
