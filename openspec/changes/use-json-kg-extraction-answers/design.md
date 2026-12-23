# Design

## Context

`kg_extract` sends four kinds of question to one configured model: extraction, name check, table shape and document card. Today each answer is a list of lines such as `FACT|f1|4|leases|...|"quote"` with a last line `END`. The strict parser rejects an answer for one wrong field count, one invented id or a missing `END`.

The pending `add-kg-extract-operator` chose this format and put off schema support. Recorded answers now show the price. The most common errors were `END:` instead of `END`, answers that ran to the token limit, and ids that were never declared.

## Goals / Non-Goals

**Goals:** the same prompts, schemas and code for every model; no lost chunk because of a format error; no weaker check.

**Non-Goals:** see the proposal.

## Decisions

### One JSON object for each kind of question

The schemas are plain dictionaries in `answer_schemas.py`. Every property is required and no other is allowed, because strict providers accept only such schemas. A field without a value is an empty string.

In a fact, `quote` comes first. The model then picks its support before it writes the statement.

*Alternative: keep the lines and accept more variants.* This repairs the errors seen so far and waits for the next model's errors. Rejected.

*Alternative: Pydantic models.* The answers must also be read when nothing enforces the schema, entry by entry. A model class would reject the whole answer, so it would need the same reading code beside it. Rejected.

### The provider enforces the schema when it can

`ModelCaller` sends `response_format` with each request. When the provider rejects the request (HTTP 400 or 422), the same request is sent once without the schema:

- If that succeeds, the answer is used. When no schema was accepted before, one warning is logged and no schema is sent for the rest of the batch. When one was, the rejection concerns this request only.
- If it also fails, the request itself was wrong. The error goes up as before and the schema stays on.

Other errors, such as a timeout or a server error, are not repeated here. The adapters already retry them. There is no list of providers or models that support schemas, because such a list goes stale.

### Each entry is read on its own

An entry without a required field is left out and counted in `entries_left_out`. A participant without a name is counted too, but its fact stays and is flagged, so nobody takes it for a complete fact. A participant with a name and no role stays linked under the neutral role `participant`. In the recordings the names in such entries were right. A chunk that is missing from the answer, or whose facts are all unusable, counts as unanswered and is asked again. It never becomes `empty`. An answer that is no complete object is malformed and follows the existing single retry on a smaller piece.

The name check stays strict: every candidate must be decided exactly once, because a missing decision has no safe default.

### Things are linked by name

Models made up ids and then mixed them. Now a fact gives the name of its participant, and code links it to the entity with the same normalized name in the same answer.

One thing is lost. A model could give two ids to one name to keep two things apart. In 793 recorded answers it did so three times: once rightly, for a novel and its film, and twice wrongly, for one company. Two people with one name are still kept apart when the text adds a bracketed qualifier, as in "Alex Lee (tenant)" and "Alex Lee (guarantor)". A fact that only says "Alex Lee" is then flagged and not linked by a guess.

### Layers

Everything stays in `core/operators/extract/kg/application`. The operator still talks to `LLMInferencePort` only. Two small changes are outside: the client in `integrations/watsonx` passes `response_format` on, and `LLMAdapterFactory` passes `extra_body` from the provider settings to the LiteLLM adapter.

### What it replaces

It replaces the line grammar, the strict line parser and the decision to put off schemas in the pending `add-kg-extract-operator` design. Its requirements on quotes, admission, chunk outcomes and retries stay.

## Risks / Trade-offs

- **A forced format can make answers worse.** Published tests report this for some tasks. The measurement below therefore counts true facts and not only parsed ones.
- **Longer answers.** JSON repeats its field names. Many answers in the measurement were longer than the default limit of 2,048 tokens. An answer that is cut off is asked again in smaller parts, which costs time. The readme recommends 8,192 or more. The default stays, because a small local model may not allow more.
- **Two things with one name.** See above. Without a bracketed qualifier they become one entity.
- **A provider that ignores the schema without an error.** The answers are still read entry by entry, and `entries_left_out` and failed chunks show the problem.
- **Rejected for another reason.** A request that is too long is sent twice before it fails.

## Measured result

Two open models were measured: model A with 120 billion parameters and model B with 35 billion, which can also think before it answers. The prompt was written with 12 documents and then frozen. The other 31 documents were never looked at while writing it. The JSON numbers come from the finished code, which read the recorded answers. The output limit was 8,192 tokens.

**Accepted facts from the model, and chunks lost in brackets:**

| Model | 12 documents, lines | 12 documents, JSON | 31 unseen documents, lines | 31 unseen documents, JSON |
|---|---|---|---|---|
| A | 126 (5) | 187 (0) | 288 (28) | 394 (0) |
| B | 17 (26) | 187 (0) | 177 (50) | 559 (0) |
| B, thinking | 66 (31) | 229 (0) | 85 (125) | 680 (0) |

The 12 documents have 59 chunks and the 31 documents have 173.

**Known answers:** The unseen documents come with questions. 157 of the answers are short enough to look for in the text of the accepted facts.

| Model | Found, lines | Found, JSON |
|---|---|---|
| A | 46 | 53 |
| B | 25 | 60 |
| B, thinking | 8 | 71 |

Most of the 157 answers are still not in a fact. The format does not solve that.

**Without an enforced schema**, on the 12 documents with an earlier version of the reading code: model A had 163 accepted facts and lost 10 chunks, model B had 192 and lost none.

**Are the facts true?** Another model judged 280 accepted facts of the unseen documents, spread over the documents, without knowing where they came from.

| Source | True | False | Unclear |
|---|---|---|---|
| A, lines | 65 | 1 | 4 |
| A, JSON | 63 | 2 | 5 |
| B, JSON | 66 | 2 | 2 |
| B, thinking, JSON | 64 | 3 | 3 |

Of the 210 facts from JSON answers, 7 are false (3.3%). With 70 facts for each source, the small differences between the rows prove nothing. The false facts give a total or a tax amount to the wrong label or line, or take the header of a tax form for the employer. The format does not cause or prevent that.

Not measured: the JSON versions of the class-field section and of the card, beyond a trial with one document, and the watsonx service itself.

## Migration

No setting and no stored format changes. A library gets the better graph when its flow runs again. To go back, revert the change.
