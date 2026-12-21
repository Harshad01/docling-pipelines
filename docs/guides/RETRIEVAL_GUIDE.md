# Retrieval Guide

This guide covers the interim retrieval agent. This version documents the graph tool contracts only.

## Graph Tool Contracts

The graph arm of the agent adds five read-only tools to the baseline `describe_library` and `vector_search`. Each tool takes the arguments below, rejects any other key, and returns a list of items plus an `incomplete` flag with reason codes. Arguments and limits come from the generated tool schemas.

### Availability

- The tools exist only when the server enables the graph arm and the model is called in native tool mode. In plan mode, and in the baseline arm, the model sees no graph tool, no graph prompt text and no graph key in the response.
- A run gets a `graph_id` for a target only when the target is reachable, mapped to a server connection and holds at least one completed document the caller may read. `describe_library` lists these handles.
- A target with an unmapped connection, failed credentials, an unreachable store, an empty namespace or a vector embedding model outside the allowlist gets no handle. The response reports `unavailable` coverage. The agent never falls back to the `default` connection.
- A `graph_id` is opaque and valid for one run. A made-up or foreign value gets the same generic refusal as an unknown one.
- Every call re-reads library membership, source revisions and ACLs, so a revoked caller or a removed document set drops out of the next call.

### `find_entities`

Looks up visible entities by normalized name or alias substring.

| Argument | Type | Required | Notes |
|---|---|---|---|
| `graph_id` | string | required | Handle from `describe_library` |
| `name` | string | required | 1 to 512 characters |
| `entity_type` | string or null | optional | Exact type filter |
| `limit` | integer | optional | default 20, max 50 |

Items carry `entity_id`, `name`, `entity_type`, the matched aliases and the sources of each alias. Entity IDs are opaque and bound to the handle.

### `expand_entity`

Returns accepted facts that involve one entity.

| Argument | Type | Required | Notes |
|---|---|---|---|
| `graph_id` | string | required | Handle from `describe_library` |
| `entity_id` | string | required | From `find_entities` or a fact role |
| `relation` | string or null | optional | Exact predicate filter |
| `limit` | integer | optional | default 20, max 50 |

Items are facts in the public fact shape below.

### `find_path`

Finds paths of at most two distinct facts between two entities.

| Argument | Type | Required | Notes |
|---|---|---|---|
| `graph_id` | string | required | Handle from `describe_library` |
| `start_entity_id` | string | required | Must differ from `end_entity_id` |
| `end_entity_id` | string | required | Must differ from `start_entity_id` |
| `limit` | integer | optional | default 5, max 20 |

Items hold `entity_ids` (two or three) and `steps`; each step has `from_entity_id`, `from_role`, a fact, `to_role` and `to_entity_id`. An empty complete result means no visible bounded path, not that none exists.

### `get_facts`

Returns accepted facts by ID or by owning document. Give exactly one selector.

| Argument | Type | Required | Notes |
|---|---|---|---|
| `graph_id` | string | required | Handle from `describe_library` |
| `fact_ids` | list of strings or null | optional | 1 to 50 distinct IDs |
| `document_id` | string or null | optional | Facts owned by this document |

### `get_chunk_context`

Reads source chunks with their facts and entity IDs.

| Argument | Type | Required | Notes |
|---|---|---|---|
| `graph_id` | string | required | Handle from `describe_library` |
| `chunks` | list of objects | required | 1 to 10 items, each with `document_id` and `chunk_sequence_number` (integer, 0 or more) |
| `neighbors` | integer | optional | default 0, max 2 |

Items hold `document_id`, `chunk_sequence_number`, `seed`, `facts` and `entity_ids`. A chunk that adds nothing new produces no item. The graph never trusts a chunk reference: one it did not store gets the same indication as a hidden one.

Chunk references from vector hits may seed this tool only when the vector index maps the original graph chunk sequence number for the hit. Without that mapping the agent does not pass a sequence taken from a hit.

### Public fact shape

Every fact has these keys, all present: `graph_id`, `fact_id`, `document_id`, `statement`, `predicate`, `roles`, `attributes_json`, `anchor_kind`, `anchor_id`, `sources` and `evidence`. Each evidence entry has `document_id`, `chunk_sequence_number`, `quote`, `quote_start`, `quote_end`, `source_refs`, `pages`, `source_text`, `document_name` and `document_location`. Values the source does not provide, such as `pages`, are `null`. A fact whose evidence cannot be proved against an authorized source chunk is left out.

### Completeness and reason codes

| Reason | Meaning |
|---|---|
| `result_limit` | More results exist than the call returns |
| `fanout_limit` | A traversal was cut at its expansion bound |
| `candidate_limit` | The candidate search was cut at its bound |
| `output_limit` | Items were removed to fit the output cap |
| `deadline` | The call or run ran out of time |
| `unavailable` | A target or store could not be read |
| `source_unavailable` | Evidence was removed because its source could not be proved |

The response carries `graph_evidence` and `graph_coverage` in `additional_info` in the graph arm only. Coverage lists a reason set and one entry per call; incomplete coverage makes the run status `partial`.
