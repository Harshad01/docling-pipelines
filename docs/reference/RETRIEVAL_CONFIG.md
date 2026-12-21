# Retrieval Configuration Reference

This document defines the configuration schema for the `retrieval` section in `docling-pipelines-config.yaml`. These settings govern the retrieval service, graph stores, embedding model allowlists, vector databases, and agent budget limits.

## Table of Contents

- [Overview](#overview)
- [Configuration schema](#configuration-schema)
- [Top-level retrieval settings](#top-level-retrieval-settings)
- [Graph stores configuration](#graph-stores-configuration)
  - [Named connection resolution](#named-connection-resolution)
  - [Credential expansion](#credential-expansion)
  - [File backend](#file-backend)
  - [Neo4j backend](#neo4j-backend)
- [Embeddings configuration](#embeddings-configuration)
  - [Allowed models map](#allowed-models-map)
- [LLM configuration](#llm-configuration)
- [Vector stores configuration](#vector-stores-configuration)
- [Retrieval agent settings and budgets](#retrieval-agent-settings-and-budgets)
  - [Agent execution settings](#agent-execution-settings)
  - [Run budget parameters](#run-budget-parameters)
  - [Async queue settings](#async-queue-settings)
- [Complete configuration example](#complete-configuration-example)
- [Related documentation](#related-documentation)

---

## Overview

The `retrieval` block in `docling-pipelines-config.yaml` configures server-side retrieval capabilities. Derivative cards reference connection labels and model IDs, while real endpoints, credentials, and budget ceilings remain defined exclusively on the server.

---

## Configuration schema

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
        uri: bolt://${NEO4J_HOST}:${NEO4J_PORT}
        user: ${NEO4J_USER}
        password: ${NEO4J_PASSWORD}
        database: neo4j

  embeddings:
    default_provider: litellm
    allowed_models:
      litellm:
        - "*"
      watsonx:
        - ibm/granite-embedding-125m-english

  llm:
    provider: litellm
    config:
      model: ${LLM_MODEL_NAME}
      api_base: ${LLM_API_BASE}
      api_key: ${LLM_API_KEY}

  vector_stores:
    opensearch:
      host: ${OPENSEARCH_HOST}
      port: 9200
      username: ${OPENSEARCH_USER}
      password: ${OPENSEARCH_PASSWORD}

  agent:
    enabled: true
    max_concurrent_runs: 4
    max_llm_calls: 8
    max_tool_calls: 12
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

## Graph stores configuration

The `retrieval.graph_stores` section defines server connection mappings for graph backends (`file` and `neo4j`).

### Named connection resolution

Graph derivatives in document sets store a `backend` and an optional `connection` label. The server maps `(backend, connection)` to a configuration block:

- **Nested blocks**: When a backend block maps connection names (e.g., `default`, `analytics`), the reader looks up the specific label requested by the derivative.
- **Flat block fallback**: If a backend block contains connection properties directly without nested names, the block is treated as the `default` connection.
- **Default resolution**: If a derivative omits `connection`, specifies `null`, or specifies `"default"`, it resolves to the `default` connection entry.
- **No unmapped fallback**: If a derivative requests a named connection label (e.g., `"analytics"`) that is not configured under that backend, the target is marked `unavailable` with response status `partial`. It **never** falls back to `default`.

### Credential expansion

Environment variables in connection settings are expanded using the `${VAR}` syntax:
- A setting string matching exactly `${VAR}` is replaced with the value of the environment variable `VAR`.
- If the referenced environment variable is unset, the reader raises an error and marks the connection `unavailable`.
- Bare strings (e.g., `NEO4J_PASSWORD`) are not treated as environment references and are passed literally.

### File backend

Configured under `retrieval.graph_stores.file.<connection>`.

| Key | Type | Required | Description |
| --- | --- | :---: | --- |
| `storage_path` | string | Yes | Filesystem path to the DuckDB graph database file. |

### Neo4j backend

Configured under `retrieval.graph_stores.neo4j.<connection>`.

| Key | Type | Required | Description |
| --- | --- | :---: | --- |
| `uri` | string | Yes | Bolt connection URI (e.g., `bolt://${NEO4J_HOST}:${NEO4J_PORT}`). |
| `user` | string | Yes | Neo4j username. |
| `password` | string | Yes | Neo4j password reference (e.g., `${NEO4J_PASSWORD}`). |
| `database` | string | No | Target database name. Defaults to `neo4j`. |

---

## Embeddings configuration

Configured under `retrieval.embeddings`. Controls model admission before issuing graph handles and executing queries.

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `default_provider` | string \| null | `null` | Fallback provider name when a target derivative omits provider metadata. |
| `allowed_models` | map of lists | `{}` | Map of provider names to lists of permitted embedding model IDs. |

### Allowed models map

Each entry maps an embedding provider name to allowed model IDs:

```yaml
retrieval:
  embeddings:
    default_provider: litellm
    allowed_models:
      litellm:
        - "*"
      watsonx:
        - ibm/granite-embedding-125m-english
```

- Specifying `"*"` allows any model ID for that provider.
- If a provider has no entry, or if a model is not listed, targets using that model are rejected with `embedding_model_not_allowed`, marked `unavailable`, and reported with status `partial`.
- Lexical-only graphs (where `resolution.embedding` is `null`) bypass allowlist checks.

---

## LLM configuration

Configured under `retrieval.llm`. Defines the model adapter used by the retrieval agent.

| Key | Type | Required | Description |
| --- | --- | :---: | --- |
| `provider` | string | Yes | LLM provider name (e.g., `litellm`, `watsonx`, `ollama`). |
| `config` | map | Yes | Provider-specific connection and authentication parameters. |

---

## Vector stores configuration

Configured under `retrieval.vector_stores`. Defines backend connection settings for vector retrieval and chunk hydration.

| Key | Type | Description |
| --- | --- | --- |
| `opensearch` | map | OpenSearch cluster connection settings (`host`, `port`, `username`, `password`). |
| `milvus` | map | Milvus connection settings (`host`, `port`, `user`, `password`). |
| `weaviate` | map | Weaviate connection settings (`url`, `api_key`). |

---

## Retrieval agent settings and budgets

Configured under `retrieval.agent` and `retrieval.async_queue`.

### Agent execution settings

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `enabled` | boolean | `false` | Enables agent search endpoints. Both `retrieval.enabled` and `retrieval.agent.enabled` must be `true`. |
| `max_concurrent_runs` | integer | `4` | Maximum number of concurrent agent queries executing across the server. |

### Run budget parameters

These parameters set the maximum resource consumption allowed for a single agent query:

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `max_llm_calls` | integer | `8` | Maximum LLM invocations per query run. |
| `max_tool_calls` | integer | `12` | Maximum tool invocations per query run across all tools. |
| `max_elapsed_ms` | integer | `120000` | Hard wall-clock timeout for the run in milliseconds (120 seconds). |
| `max_tool_result_chars` | integer | `8000` | Maximum character length for a single tool result payload. |
| `max_synthesis_chars` | integer | `30000` | Maximum cumulative characters allowed in the synthesis context. |
| `synthesis_reserve_ms` | integer | `15000` | Milliseconds reserved at the end of the run to synthesize the final answer (15 seconds). Must be less than `max_elapsed_ms`. |

### Async queue settings

Configured under `retrieval.async_queue`.

| Key | Type | Default | Description |
| --- | --- | ---: | --- |
| `max_depth` | integer | `100` | Maximum number of pending async query jobs allowed in the queue (`max_pending_jobs`). When full, new submissions receive `503 Service Unavailable` with error code `queue_full`. |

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
      secondary:
        storage_path: ./data/graphs/secondary.duckdb
    neo4j:
      default:
        uri: bolt://${NEO4J_HOST}:${NEO4J_PORT}
        user: ${NEO4J_USER}
        password: ${NEO4J_PASSWORD}
        database: neo4j

  embeddings:
    default_provider: litellm
    allowed_models:
      litellm:
        - "*"
      watsonx:
        - ibm/granite-embedding-125m-english

  llm:
    provider: litellm
    config:
      model: ${LLM_MODEL_NAME}
      api_base: ${LLM_API_BASE}
      api_key: ${LLM_API_KEY}

  vector_stores:
    opensearch:
      host: ${OPENSEARCH_HOST}
      port: 9200
      username: ${OPENSEARCH_USER}
      password: ${OPENSEARCH_PASSWORD}

  agent:
    enabled: true
    max_concurrent_runs: 4
    max_llm_calls: 8
    max_tool_calls: 12
    max_elapsed_ms: 120000
    max_tool_result_chars: 8000
    max_synthesis_chars: 30000
    synthesis_reserve_ms: 15000

  async_queue:
    max_depth: 100
```

---

## Related documentation

- [Graph Retrieval Tools Guide](../guides/RETRIEVAL_GRAPH_TOOLS_GUIDE.md)
- [Global Configuration Reference](GLOBAL_CONFIG.md)
- [Operator Reference](OPERATORS.md)
- [Secrets Guide](../guides/SECRETS_GUIDE.md)
