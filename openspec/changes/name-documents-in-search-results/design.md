## Decisions

**Read the name from the vector store.** The name stands in the same row as the passage, under the same access filter, and costs no second read. The document set holds it too, but that would be one more read for each search.

**Only a column that exists.** Milvus refuses a search that asks for a column it does not have. So the Milvus search looks at the collection first, and there is no default name: without a recorded mapping the passage has no `document_name`, and the search works as before.

**The instructions name the check.** A file name such as `scan_12.pdf` tells nothing. So the agent may also use another passage of the same document. The first wording asked for proof in the same passage or in the name. It could make the agent reject a right table, so it was changed.

## Risks

- A document name is text of the user, like the passage itself. It is data for the agent and no instruction.
- The change lowers the risk of a mixed-up document. It cannot rule it out, because the model still decides.

## Measured

Ten questions for one figure of one company, each asked four times, in a library of 94 documents with 12 earnings reports. The answers were checked by hand against the known figures.

| | with names | without names |
|---|---|---|
| Right figure | 37 of 40 | 40 of 40 |
| Right figure, wrong unit | 1 | 0 |
| No figure found | 2 | 0 |
| Figure of another company | 0 | 0 |
| Model calls per question | 6.3 | 6.8 |

The mix-up that led to this change did not happen again in either run, so this test shows no gain in accuracy. The two answers without a figure were the same question. Asked four more times with names, it was answered right each time. The difference is small enough to be chance, but it was not proved to be.
