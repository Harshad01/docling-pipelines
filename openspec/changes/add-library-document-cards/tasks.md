# Tasks

## 1. Read the cards

- [ ] 1.1 [backend] (1 h) Add the card read as its own optional read port, with the access predicate that the table read uses and separate outcomes for an unreadable document and a missing card
- [ ] 1.2 [backend] (2 h) Implement it in the DuckDB document set reader by reusing the two-step read of the table tools, with one query per step; test a missing column, a malformed card, a revoked row and a changed revision

## 2. Overview and list

- [ ] 2.1 [backend] (2 h) Add the service that groups kinds and pages documents over the library population; test merged spellings, more than 20 kinds, equal counts, duplicate IDs, conflicting revisions, an unreadable row and an expired deadline
- [ ] 2.2 [backend] (1 h) Add kinds to `describe_library`; test that a failed card read keeps the counts
- [ ] 2.3 [backend] (2 h) Add `list_documents` with kind, words and offset; test paging, a page cut by the output limit, both filters, cut text and the note about card text
- [ ] 2.4 [backend] (1 h) Leave both out when the store does not support card reads; test that the agent starts

## 3. Evidence rules

- [ ] 3.1 [backend] (1 h) Record the documents of delivered pages for the check at the end of the run; test a revoked listed document and a changed document that was only counted
- [ ] 3.2 [backend] (1 h) Keep card results out of the citation guard's known documents; test a citation with a card only, and with a card followed by a passage
- [ ] 3.3 [backend] (1 h) Allow the tool name in the result trace; test submit and poll through the route
- [ ] 3.4 [backend] (1 h) Extend the agent prompt with the overview, the new tool and the rule that a card proves nothing

## 4. Verify

- [ ] 4.1 [backend] (1 h) Run the unit and integration tests of retrieval, document sets and the agent route
- [ ] 4.2 [backend] (2 h) Run the live check through the REST route on a library with at least three document kinds: which documents exist, find one by kind and word, then answer from its passages. Measure the overview with 10,000 documents on disk and with parallel runs
- [ ] 4.3 [backend] (1 h) Update the retrieval agent documentation with the new tool
- [ ] 4.4 [backend] (1 h) Run `openspec validate add-library-document-cards --strict` and pre-commit on the changed range
