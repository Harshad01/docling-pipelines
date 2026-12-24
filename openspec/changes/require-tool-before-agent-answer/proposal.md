# Proposal

## Why

The retrieval agent takes any reply that has text and no tool call as the final answer. A model sometimes replies this way before it has looked anything up. Two cases were seen:

- The model wrote its tool call as plain text. The user got this text as the answer, after one second and with the status `success`.
- The model answered a question about a contract from its own knowledge. The answer was made up, and its status was `success` too.

In both cases the run had not called one tool, so nothing from the library supported the answer.

## What Changes

- A reply that comes before the first tool call is not an answer. The agent reminds the model once to use a tool.
- If the model still calls no tool, the agent asks for the final answer with the existing instruction to use only tool results. The result is then marked partial.
- A run in which the model calls a tool at once does not change.

## Capabilities

### New Capabilities

- `backend/agent-answer-basis`: When the agent accepts a reply as its answer.

### Modified Capabilities

- None in the merged spec tree.

## Non-goals

- Reading a tool call out of plain text. The form differs from model to model, and the reminder needs no knowledge of it.
- Checking whether an answer after a tool call is right. The citation checks stay as they are.
- New settings, routes or dependencies.

## Impact

**Layer: backend-only.** Affected code: the agent loop, the runner that starts it and one new prompt file. Stored data does not change, so no flow has to run again.

A question that needs no search, such as a greeting, can now use up to two more model calls and can end as partial.
