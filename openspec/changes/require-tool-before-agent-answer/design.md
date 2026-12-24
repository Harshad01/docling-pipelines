# Design

## Context

`AgentLoop.run` ends as soon as a reply has text and no tool call. It does not look at whether the run has read anything. The model server normally turns a tool call into a structured field. When the model writes the call in a slightly wrong form, the server leaves it in the text.

## Decisions

**Count tool calls, not words.** The loop already counts tool calls. A count of zero means that nothing from the library is in the conversation, whatever the text says. This covers both seen cases and every model. A search for known markers would cover one model and miss the made-up answer.

**Remind once.** A second reminder costs time and seldom helps a model that ignored the first. The reminder is a file next to the other prompts.

**Use the final answer call that exists.** It has no tools and says to use only tool results. A model without results can then only say that it found nothing. The run is marked incomplete, because the library was not read.

## Measured

One model (Qwen4 35B), first turn of a run, without running the tools.

| Case | Turns | Real tool call after the reminder |
|---|---|---|
| The seen text with a tool call written as text, two questions | 40 | 40 |
| A made-up answer to a contract question | 20 | 20 |

In 120 first turns over 60 different questions, 2 had no tool call. Both refused a question that the library cannot answer, and both called a tool after the reminder.

## Risks

- A greeting or a question about the agent itself takes up to two more model calls and can end as partial.
- A call written as text after the first real tool call is still taken as the answer. This was not seen.
- The rule does not check that the tool was useful. A model may call `describe_library` and then guess. The prompt and the citation checks cover that case as before.
