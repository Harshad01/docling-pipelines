# Tasks

## 1. Send the schema

- [x] 1.1 [backend] (1 h) Send `response_format` from the watsonx client; verify with a unit test that the request body holds the schema when one is given and no such field otherwise
- [x] 1.2 [backend] (2 h) Let the model caller send the schema of its step and go on without it when the provider rejects it; test accepted, rejected, provider down, and one warning per batch
- [x] 1.3 [backend] (0.5 h) Pass `extra_body` from the provider settings to the LiteLLM adapter; test that it is passed when set and absent otherwise

## 2. Ask for JSON and read it

- [x] 2.1 [backend] (2 h) Add the schemas and version 2 of the extraction, class-field, name-check, table-shape and card prompts; test that each prompt names every field of its schema and that its example parses
- [x] 2.2 [backend] (2 h) Read the JSON answers into the existing parsed records and remove the line parser; test each scenario of "One bad entry costs only itself" and "Things are linked by name"
- [x] 2.3 [backend] (1 h) Count entries left out in the run metadata; update the operator readme, its troubleshooting section and the operator reference

## 3. Measure

- [x] 3.1 [backend] (2 h) Repeat the measurement of the design with the finished code: two models, the same unseen documents. The accepted facts of each model may not fall below the numbers of the design by more than 10%
- [x] 3.2 [backend] (2 h) Judge accepted facts of both models against their documents without showing the model. At most 5% may be false
- [ ] 3.3 [backend] (1 h) Run one real flow with each model and compare failed chunks, accepted facts and time

## 4. Close

- [x] 4.1 [backend] (1 h) Run the unit tests of the operator, the adapters and the graph, `openspec validate use-json-kg-extraction-answers --strict`, and pre-commit on the changed range
