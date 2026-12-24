# Tasks

## 1. Agent loop

- [x] 1.1 [backend] (1 h) Remind the model once when it replies before its first tool call; test a call written as text, an answer without a search and a run that calls a tool first
- [x] 1.2 [backend] (1 h) Ask for the final answer and mark the run incomplete when the reminder is ignored; test the limits and the status of the result

## 2. Verify

- [x] 2.1 [backend] (1 h) Run the unit and integration tests of retrieval
- [x] 2.2 [backend] (1 h) Send the reminder to the model after replies without a tool call and count how often it then calls a tool
- [x] 2.3 [backend] (1 h) Run `openspec validate require-tool-before-agent-answer --strict` and pre-commit on the changed range
