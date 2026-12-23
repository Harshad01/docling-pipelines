# Proposal

## Why

The extractor asks for a text format of its own: one record per line, fields separated by `|`, and a last line `END`. Only this project uses it. One wrong line makes the whole answer unusable, and a model that writes `END:` loses every fact of a chunk.

This punishes some models much more than others. On 12 documents, one model lost 5 of 59 chunks to format errors and another lost 26. The second model had read the documents well. With a JSON format both lost none, and both had more accepted facts.

A graph should not depend on how well one model knows a private format.

## What Changes

- Extraction, the name check, the table-shape check and the document card ask for one JSON object. Its schema is sent with the request, so a provider that enforces schemas cannot return a broken entry.
- A provider that rejects schemas still works. The operator asks again without one, warns once, and reads the JSON from the text.
- One incomplete entry costs only itself. It is left out and counted, and the rest of the answer is used.
- Facts name their participants instead of using ids that the model makes up.
- The watsonx client passes `response_format` on, and the LiteLLM adapter passes `extra_body` on. Today both are dropped without a word. `extra_body` is how a flow turns on the thinking mode of a model.
- The five prompts get version 2. Only the part about the format changes. The line parser is removed.

The checks of quotes, names and values stay as they are. No model name appears in the code.

## Capabilities

### New Capabilities

- `backend/kg-model-answers`: The answer format that extraction asks of any language model, and what happens to an incomplete or wrong answer.

### Modified Capabilities

- None in the merged spec tree. The change builds on the pending `backend/kg-extract-operator` and replaces its line format, which was chosen while schema support was put off.

## Non-goals

- Other extraction rules in the prompts, or prompts for single models.
- A second model pass, or a model that judges facts.
- A new default model or a new default for `max_output_tokens`.
- Schemas for other operators that call a language model.
- Frontend work, REST routes, new Arrow columns, or a change of the stored graph.

## Impact

**Layer: backend-only.** Affected operator: `kg_extract`. Affected adapters: the watsonx client and the factory that builds the LiteLLM adapter. The LiteLLM client already passes `response_format` on. Flow settings stay the same. The run metadata gets one more count, `entries_left_out`. A library gets the better graph only after its flow runs again.
