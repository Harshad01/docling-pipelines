# Retrieval Configuration Reference

This document defines the `retrieval` section of `docling-pipelines-config.yaml`. These settings govern the retrieval
service, graph stores, embedding model allowlists, the agent model, vector stores, and agent budget limits.

## Table of Contents

- [Overview](#overview)
- [Complete configuration example](#complete-configuration-example)
- [Top-level retrieval settings](#top-level-retrieval-settings)
- [Named connections and credentials](#named-connections-and-credentials)
  - [Named connection resolution](#named-connection-resolution)
  - [Credential expansion](#credential-expansion)
- [Graph stores configuration](#graph-stores-configuration)
  - [File backend](#file-backend)
  - [Neo4j backend](#neo4j-backend)
- [Embeddings configuration](#embeddings-configuration)
  - [Allowed models map](#allowed-models-map)
  - [Embedding providers](#embedding-providers)
- [LLM configuration](#llm-configuration)
- [Vector stores configuration](#vector-stores-configuration)
- [Retrieval agent settings and budgets](#retrieval-agent-settings-and-budgets)
  - [Agent execution settings](#agent-execution-settings)
  - [Run budget parameters](#run-budget-parameters)
  - [Async queue settings](#async-queue-settings)
- [Related documentation](#related-documentation)

---

## Overview

The `retrieval` block configures server-side retrieval. Derivative cards reference connection labels and model IDs,
while real endpoints, credentials, and budget ceilings stay on the server.

The [complete configuration example](#complete-configuration-example) is the one canonical example. The sections after
it describe each block and show only the keys they discuss.

---

## Complete configuration example

```yaml
retrieval:
  enabled: true
  default_limit: 10

  graph_stores:
    file:
      default:
        storage_path: ./data/graphs/default.duckdb
      analytics:
        storage_path: ./data/graphs/analytics.duckdb
    neo4j:
      default:
        uri: ${NEO4J_URI}
        username: ${NEO4J_USER}
        password: ${NEO4J_PASSWORD}
        database: neo4j

  embeddings:
    default_provider: litellm
    allowed_models:
      litellm:
        - "*"
      watsonx:
        - ibm/granite-embedding-125m-english
    providers:
      litellm:
        api_base: ${EMBEDDING_API_BASE}
        api_key: ${EMBEDDING_API_KEY}

  llm:
    provider: litellm
    model_id: gpt-4o-mini
    provider_config:
      api_base: ${LLM_API_BASE}
      api_key: ${LLM_API_KEY}

  vector_stores:
    milvus:
      default:
        host: localhost
        port: 19530
        database: default
        auth_type: standalone
    opensearch:
      default:
        host: ${OPENSEARCH_HOST}
        port: 9200
        username: ${OPENSEARCH_USER}
        password: ${OPENSEARCH_PASSWORD}
        use_ssl: true
        verify_certs: true

  agent:
    enabled: true
    graph_tools: false
    max_concurrent_runs: 4
    max_llm_calls: 16
    max_tool_calls: 24
    max_elapsed_ms: 120000
    max_tool_result_chars: 8000
    max_synthesis_chars: 30000
    synthesis_reserve_ms: 15000

  async_queue:
    max_depth: 100
```

---

## Top-level retrieval settings

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `enabled` | boolean | `false` | Master switch for the retrieval API and agent services. |
| `default_limit` | integer | `10` | Default maximum number of results when a query omits `search_config.limit`. |

---

## Named connections and credentials

`retrieval.graph_stores` and `retrieval.vector_stores` share one structure and one resolver.

### Named connection resolution

Graph derivatives in document sets store a `backend` and an optional `connection` label. The server maps
`(backend, connection)` to a configuration block under `<backend>.<connection>`:

- **Nested blocks**: When every value of a backend block is a mapping, the keys are connection names (for example
  `default`, `analytics`) and the reader looks up the label the derivative requests.
- **Flat block**: If a backend block has no mapping values, the whole block is the `default` connection.
- **Invalid block**: A block that mixes mapping and non-mapping values, or that has an invalid connection label, is
  ignored as a whole. The backend then has no connections and its targets are `unavailable`.
- **Default label**: A derivative that omits `connection`, sets it to `null`, or sets it to `"default"` resolves to
  the `default` entry.
- **No fallback**: A derivative that requests a label that is not configured under its backend (for example
  `"analytics"`) is marked `unavailable` and the response status is `partial`. It never falls back to `default`.

### Credential expansion

Connection settings, `retrieval.llm.provider_config`, and `retrieval.embeddings.providers.<provider>` use `${VAR}`
expansion:

- A value that is exactly one `${VAR}` reference is replaced with the value of the environment variable `VAR`.
- A reference inside a longer string, such as `bolt://${HOST}:7687`, is not expanded and is passed literally. Put the
  whole value in one variable.
- Bare strings such as `NEO4J_PASSWORD` are passed literally.
- If the referenced variable is unset, a graph or vector store connection becomes `unavailable`. An unset reference in
  `retrieval.llm.provider_config` keeps the agent disabled.

---

## Graph stores configuration

The `retrieval.graph_stores` section maps connection labels to the `file` and `neo4j` backends.

### File backend

Configured under `retrieval.graph_stores.file.<connection>`.

| Key | Type | Required | Description |
| --- | --- | :---: | --- |
| `storage_path` | string | Yes | Filesystem path to an existing DuckDB graph file. `:memory:` is rejected. |

### Neo4j backend

Configured under `retrieval.graph_stores.neo4j.<connection>`.

| Key | Type | Required | Description |
| --- | --- | :---: | --- |
| `uri` | string | Yes | Bolt connection URI, usually one `${NEO4J_URI}` reference or a literal URI. |
| `username` | string | Yes | Neo4j user name. |
| `password` | string | Yes | Neo4j password, usually a `${NEO4J_PASSWORD}` reference. |
| `database` | string | No | Target database name. Defaults to `neo4j`. |

---

## Embeddings configuration

Configured under `retrieval.embeddings`. Controls model admission before graph handles are issued, and the embedding
model used for query vectors.

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `default_provider` | string \| null | `null` | Fallback provider name when a target derivative omits provider metadata. |
| `allowed_models` | map of lists | `{}` | Map of provider names to lists of permitted embedding model IDs. |
| `providers` | map of maps | `{}` | Connection settings per embedding provider. See [Embedding providers](#embedding-providers). |

### Allowed models map

Each entry maps an embedding provider name to its allowed model IDs, as in the example above.

- `"*"` allows any model ID for that provider.
- If a provider has no entry, or a model is not listed, targets that use the model are rejected with
  `embedding_model_not_allowed`, marked `unavailable`, and reported with status `partial`.
- A null model ID is denied.
- Lexical-only graphs (where `resolution.embedding` is `null`) bypass allowlist checks.

### Embedding providers

`retrieval.embeddings.providers.<provider>` holds the settings the query embedder passes to the embedding adapter of
that provider, such as `api_base` and `api_key`. Values are expanded as described in
[Credential expansion](#credential-expansion). A provider without an entry gets an empty settings map.

---

## LLM configuration

Configured under `retrieval.llm`. Defines the chat model of the retrieval agent. The agent stays disabled when the
provider or model ID is missing, or when the provider cannot call tools.

| Key | Type | Required | Description |
| --- | --- | :---: | --- |
| `provider` | string | Yes | LLM provider name (for example `litellm`). |
| `model_id` | string | Yes | Model identifier passed to the provider. Used literally; `${VAR}` is not expanded here. |
| `provider_config` | map | No | Provider connection and authentication settings, such as `api_base` and `api_key`. |

---

## Vector stores configuration

Configured under `retrieval.vector_stores`. Uses the same `<backend>.<connection>` structure as graph stores, and a
flat block is the `default` connection. Baseline vector search reads OpenSearch and Milvus.

### OpenSearch

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `host` | string | `localhost` | OpenSearch host. |
| `port` | integer | `9200` | OpenSearch port. |
| `username` | string | none | User name. Basic authentication is used only when both `username` and `password` are set. |
| `password` | string | none | Password, usually a `${VAR}` reference. |
| `use_ssl` | boolean | `true` | Connect over TLS. |
| `verify_certs` | boolean | `true` | Verify the server certificate. |

### Milvus

Use the same connection settings as the Milvus Vector DB node, including its `database`. A local pod normally
uses `host: localhost`, `port: 19530`, and `auth_type: standalone`. Named connections must match the document set's
data card. The agent uses the index's dense metric and adds BM25 when the data card declares a sparse vector.
If the hybrid query fails, it falls back to a dense search within the same deadline. The agent skips Milvus
stores for protected document sets because Milvus ingestion does not write row ACLs.

Map the pipeline's `id` feature to a stored document ID field such as `document_id`. Milvus chunk primary keys
identify individual chunks and cannot be used as document IDs. Collections built without that field need
to be rebuilt before the agent can return citable hits.

---

## Retrieval agent settings and budgets

Configured under `retrieval.agent` and `retrieval.async_queue`.

### Agent execution settings

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `enabled` | boolean | `false` | Enables agent search endpoints. Both `retrieval.enabled` and `retrieval.agent.enabled` must be `true`. |
| `graph_tools` | boolean | `false` | Enables graph retrieval tools for the agent; only the exact value `true` turns it on. See the [Graph Retrieval Tools Guide](../guides/RETRIEVAL_GRAPH_TOOLS_GUIDE.md). |
| `max_concurrent_runs` | integer | `4` | Maximum number of concurrent agent queries executing across the server. |

### Run budget parameters

These parameters set the maximum resource consumption allowed for a single agent query:

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `max_llm_calls` | integer | `16` | Maximum LLM invocations per query run. |
| `max_tool_calls` | integer | `24` | Maximum tool invocations per query run across all tools. |
| `max_elapsed_ms` | integer | `120000` | Hard wall-clock timeout for the run in milliseconds (120 seconds). |
| `max_tool_result_chars` | integer | `8000` | Maximum character length for a single tool result payload. |
| `max_synthesis_chars` | integer | `30000` | Maximum cumulative characters allowed in the synthesis context. |
| `synthesis_reserve_ms` | integer | `15000` | Milliseconds reserved at the end of the run for the final answer. Must be less than `max_elapsed_ms`. |

When `max_synthesis_chars` is used up, later tool results arrive empty, also a calculated total. Raise it when the model
accepts long inputs, for example to `120000` for a model with a context of 128,000 tokens. Keep the default for a model
with 32,000 tokens.

### Async queue settings

Configured under `retrieval.async_queue`.

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `max_depth` | integer | `100` | Maximum number of pending async query jobs. When full, new submissions receive `503` with error code `queue_full`. |

---

## Related documentation

- [Graph Retrieval Tools Guide](../guides/RETRIEVAL_GRAPH_TOOLS_GUIDE.md)
- [Retrieval Table Tools Guide](../guides/RETRIEVAL_TABLE_TOOLS_GUIDE.md)
- [Global Configuration Reference](GLOBAL_CONFIG.md)
- [Operator Reference](OPERATORS.md)
- [Secrets Guide](../guides/SECRETS_GUIDE.md)
