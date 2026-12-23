# Spec Delta

## Purpose

Defines the answer format that extraction asks of any language model, and what happens to an answer that is incomplete or wrong, so that the quality of a graph does not depend on how well one model knows a private text format.

## ADDED Requirements

### Requirement: One answer format for every model
Extraction, the name check, the table-shape check and the document card SHALL ask for one JSON object with a published schema. Prompts, schemas and parsing SHALL be the same for every model and provider. No behavior SHALL depend on a model name.

#### Scenario: Another model
- **WHEN** a flow changes only its model name
- **THEN** the prompts, the schemas and the checks stay the same

### Requirement: The schema is enforced where the provider can do it
Each request SHALL carry its schema when the provider accepts one. The prompt SHALL describe the format completely, so that an answer can also be read without an enforced schema. An adapter that cannot send a schema SHALL NOT drop it silently.

#### Scenario: Provider enforces the schema
- **WHEN** the provider accepts a schema
- **THEN** every request carries the schema of its step

### Requirement: A provider without schemas still works
When the provider rejects a request with a schema, the same request SHALL be sent once without it. When that succeeds and no schema was accepted before, the rest of the document batch SHALL go on without a schema, with one warning. After a schema was accepted, a rejection SHALL concern that one request only.

#### Scenario: Provider rejects the schema
- **WHEN** the provider rejects a request with a schema and answers the same request without it
- **THEN** the answer is used, later requests carry no schema, and the log holds one warning

#### Scenario: Provider is down
- **WHEN** a request fails for another reason, such as a timeout or a server error
- **THEN** the failure is reported as a provider failure, the request is not repeated without a schema, and the next request carries the schema again

#### Scenario: One rejection after a schema worked
- **WHEN** the provider accepted a schema before, then rejects one request with a schema and answers it without
- **THEN** that answer is used, and the next request carries the schema again

#### Scenario: Request is wrong for another reason
- **WHEN** the provider rejects a request with and without a schema
- **THEN** the failure is reported, and the next request carries the schema again

#### Scenario: Text around the JSON
- **WHEN** a provider without a schema returns the object inside a code fence or after a sentence
- **THEN** the object is read, and the text around it is ignored

### Requirement: One bad entry costs only itself
An entry with an empty required field SHALL be left out and counted, and all other entries of the answer SHALL be kept. An answer that is no complete JSON object SHALL count as malformed and SHALL follow the existing bounded retry. An entry for a chunk that was not in the request SHALL be left out.

#### Scenario: Fact without a quote
- **WHEN** one of ten facts has an empty quote
- **THEN** nine facts go on to the checks, and the run metadata counts one entry left out

#### Scenario: Participant without a name
- **WHEN** a participant of a fact has an empty name
- **THEN** it is counted, and the fact is flagged with `role_reference_malformed` instead of being accepted without it

#### Scenario: Participant without a role
- **WHEN** a participant has a name but an empty role
- **THEN** it stays linked under the role `participant`, and every check still applies

#### Scenario: Answer is cut off
- **WHEN** the answer ends in the middle of an object
- **THEN** it counts as malformed, one smaller attempt follows, and an unresolved chunk is `failed`

#### Scenario: Chunk is missing
- **WHEN** a request holds three chunks and the answer has entries for two
- **THEN** the third chunk is asked again on its own and never becomes `empty`

#### Scenario: Chunk without facts
- **WHEN** an entry for a chunk holds an empty list of facts
- **THEN** the chunk has a valid answer without facts

### Requirement: Things are linked by name
A fact, party or alias SHALL refer to a named thing by the name listed in the same answer, and the model SHALL NOT invent identifiers. A fact with a participant whose name is not listed SHALL be flagged with `role_reference_malformed`. A name that stands for two things in one answer SHALL NOT be linked by a guess. The format SHALL NOT weaken any check of quotes, names or values.

#### Scenario: Participant is listed
- **WHEN** a fact names "Orchard Lane Ltd" and the same answer lists it as an entity
- **THEN** the participant is linked to that entity

#### Scenario: Participant is not listed
- **WHEN** a fact names a participant that the answer does not list
- **THEN** the fact is flagged with `role_reference_malformed`

#### Scenario: One name for two things
- **WHEN** an answer quotes "Alex Lee (tenant)" and "Alex Lee (guarantor)" and a fact names "Alex Lee"
- **THEN** two entities are kept, and the fact is flagged with `unresolved_role`

#### Scenario: Short name of an unlisted thing
- **WHEN** an alias gives a full name that the answer does not list
- **THEN** the alias is kept and flagged

#### Scenario: Valid JSON with a false quote
- **WHEN** an answer matches the schema but a quote is not in its chunk
- **THEN** the fact is flagged with `quote_not_found`

### Requirement: Server settings reach the model
With the `litellm` provider, `extra_body` in the provider settings of a flow SHALL be sent with every chat request as it is. Its content SHALL NOT be checked or changed.

#### Scenario: Thinking mode
- **WHEN** a flow sets `extra_body` to `{"chat_template_kwargs": {"enable_thinking": true}}`
- **THEN** every request of the flow's extraction carries it

#### Scenario: Nothing set
- **WHEN** a flow sets no `extra_body`
- **THEN** the requests are the same as before
