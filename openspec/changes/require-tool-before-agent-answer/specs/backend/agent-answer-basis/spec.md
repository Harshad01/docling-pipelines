# Spec Delta

## ADDED Requirements

### Requirement: No answer before a tool has run

The agent SHALL NOT accept a reply as its answer while no tool has run. A call with an unknown tool name or invalid arguments runs no tool. For the first such reply it SHALL remind the model once to call a tool, and SHALL keep the tools available. The reminder SHALL count as a model call within the limits of the run.

#### Scenario: Tool call written as text
- **WHEN** the first reply of the model holds a tool call as plain text and no real tool call
- **THEN** the text is not delivered, the model gets one reminder, and a tool that it then calls runs as usual

#### Scenario: Answer without a search
- **WHEN** the model answers at once and calls a tool after the reminder
- **THEN** the answer that follows the tool result is delivered, and the reminder alone does not make the result partial

#### Scenario: Tool call first
- **WHEN** the first reply of the model calls a tool
- **THEN** no reminder is sent and the run takes the same steps as before

#### Scenario: Call that cannot run
- **WHEN** the model only called an unknown tool, or a tool with invalid arguments, and then replies with text
- **THEN** the text is not delivered and the model gets the reminder

### Requirement: A run in which no tool ran ends as partial

If no tool has run and the model replies with text after the reminder, or the limits leave no call for a reminder, the agent SHALL end the exploration and ask for the final answer without tools, with the instruction to use only tool results. The result SHALL be marked incomplete.

#### Scenario: Model ignores the reminder
- **WHEN** the model replies with text to the question and to the reminder
- **THEN** neither text is delivered, one final answer is asked for, and the status is not `success`

#### Scenario: No model call left for a reminder
- **WHEN** the limits of the run allow no further call beyond the final answer
- **THEN** no reminder is sent, the final answer is asked for, and the status is not `success`
