## Decisions

**Read the name from the vector store.** The name stands in the same row as the passage, under the same access filter, and costs no second read. The document set holds it too, but that would be one more read for each search.

**Only a mapped column.** Milvus refuses a search that asks for a column it does not have. So there is no default name: without a recorded mapping the passage has no `document_name`, and the search works as before.

**The instructions name the check.** A file name such as `scan_12.pdf` tells nothing. So the agent has to look for the company, person or period in the passage or in the name, and search inside the right document when neither shows it.

## Risks

- A document name is text of the user, like the passage itself. It is data for the agent and no instruction.
- The change lowers the risk of a mixed-up document. It cannot rule it out, because the model still decides.
