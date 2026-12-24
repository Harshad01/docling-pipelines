# Tasks

## 1. Prompt

- [x] 1.1 [backend] (1 h) Add the letterhead rule as version 3 of the extraction prompt; test that the run metadata shows the version, that an issuer fact across another name is accepted, and that an issuer missing from the quote is flagged

## 2. Measure

- [x] 2.1 [backend] (2 h) Extract 150 invoices with the final wording. At least 95% have an accepted fact about their seller, no issuer fact names another company, and the number of accepted facts does not fall
- [x] 2.2 [backend] (2 h) Extract contracts, receipts, forms, tax papers and articles with the old and the new prompt. No document gets a false issuer, and the number of accepted facts does not fall by more than 5%

## 3. Close

- [x] 3.1 [backend] (0.5 h) Update the operator readme
- [x] 3.2 [backend] (0.5 h) Run the unit tests of the operator and the graph, `openspec validate add-document-issuer-facts --strict`, and pre-commit on the changed range
- [ ] 3.3 [backend] (1 h) Run the flow of the library again and ask questions about the invoices of one company
