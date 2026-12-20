# GraphStoreOperator

Stores each document as one revision of a source-grounded graph in Neo4j or a local file. Short name: `graph_store` · Category: Storage

## Overview

`GraphStoreOperator` is a sink. For every input document it writes the document's structure (sections and ordered
chunks) and, when the table carries the knowledge-graph columns, its entities, facts, roles and aliases. Each document
is published in one transaction and replaces its previous revision as a whole. If the write fails, the previous
revision stays in place. The operator returns the input table unchanged, so it can sit anywhere after `chunker` and
before further sinks such as `document_set`.

Entities are resolved across the documents of one `namespace`. Two mentions with the same normalized name merge only
when the quoted context around them is similar enough (`merge_above`). The graph is written for later readers, such as
retrieval tools, that query it by namespace.

## Key Features

- Neo4j and local-file (DuckDB) backends behind one graph port
- Atomic per-document publication with a completion stamp written last; a failed write keeps the previous revision
- Replacement and retraction: a changed document replaces every row it owned, and documents removed from the source are
  deleted from the graph
- Cross-document entity resolution by exact normalized name plus embedding similarity of the quoted context, with no
  name-only fallback
- Facts keep their complete evidence (document, chunk, quote and offsets); flagged facts stay visible as diagnostics
- Document-scoped aliases; conflicting definitions are recorded and not applied
- Pass-through of every input column, including `kg_document_card`
- Process-local namespace locks serialize writers of one store in the same process

## Operator Configuration

Lexical graph (structure only), local file:

```json
{
  "type": "graph_store",
  "name": "store_graph",
  "config": {
    "provider": "file",
    "namespace": "sample-library",
    "provider_config": {
      "storage_path": "./data/graph/sample-library.duckdb"
    }
  },
  "depends_on": ["chunk_documents"]
}
```

Semantic graph, Neo4j:

```json
{
  "type": "graph_store",
  "name": "store_graph",
  "config": {
    "provider": "neo4j",
    "connection": "primary",
    "namespace": "sample-library",
    "provider_config": {
      "uri": "bolt://localhost:7687",
      "username": "neo4j",
      "password": "${NEO4J_PASSWORD}"
    },
    "embedding_provider": "litellm",
    "embedding_model": "openai/nomic-embed-text",
    "embedding_provider_config": {
      "api_base": "http://localhost:11434/v1",
      "api_key": "${OLLAMA_API_KEY:-ollama}"
    },
    "merge_above": 0.88
  },
  "depends_on": ["extract_knowledge"]
}
```

The Neo4j driver is optional. Install it with the `graph` extra, for example `uv pip install -e ".[graph]"`. The file
backend needs no extra.

## Parameters

### Top-level

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `provider` | string | No | `neo4j` | `neo4j` or `file` |
| `connection` | string | No | `null` | Non-secret label of the server connection that readers use for this graph. Letters, digits, `.`, `_` and `-`, starting with a letter or digit, at most 64 characters. The writer connects with `provider_config` |
| `namespace` | string | Yes | — | Graph namespace of the library. Non-empty, without `:`. Documents and entities of different namespaces never mix |
| `provider_config` | object | Yes | — | Connection settings of the selected backend |
| `embedding_provider` | string | With KG columns | — | `litellm` or `watsonx` |
| `embedding_model` | string | With KG columns | — | Model of the embedding provider |
| `embedding_provider_config` | object | No | `{}` | Provider settings; defaults come from the shared embedding provider schema |
| `merge_above` | number | No | `0.88` | Cosine similarity, from 0 to 1, at which exactly one same-name candidate is merged |

The embedding settings are required together when the input has the KG columns, and are not needed for structure-only
input.

### Provider: `neo4j`

| Field | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `uri` | string | Yes | — | Bolt URI of the server |
| `username` | string | Yes | — | Database user |
| `password` | string | Yes | — | Password. Stored as a secret: use a Vault reference or a `${ENV_VAR}` reference, never a literal in a shared flow |
| `database` | string | No | `neo4j` | Database name |

### Provider: `file`

| Field | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `storage_path` | string | Yes | — | DuckDB file that persists the graph. `:memory:` is rejected |

The file backend supports one process writing a file at a time. Writers inside one process are serialized. For several
processes or hosts use Neo4j, and give each flow its own `namespace`.

## Output Columns

The operator adds no columns. It returns the same table object it received, with every column and the schema metadata
unchanged. This includes the optional `kg_entities`, `kg_facts`, `kg_aliases`, `kg_chunk_status` and
`kg_document_card` columns of an upstream knowledge extraction step. The card is passed through and is not read here.

### Metadata

Besides the standard counters, `metadata` holds committed counts and stage timers:

| Key | Meaning |
| --- | --- |
| `documents_written`, `documents_replaced`, `documents_deleted` | Documents committed, those that replaced a stored revision, and those removed because the source no longer has them |
| `chunks_written`, `sections_written` | Lexical nodes committed |
| `entities_created`, `entities_merged` | Newly created canonical entities and incoming local entities classified as merged |
| `facts_written`, `flagged_facts` | Facts committed, and those the extractor flagged |
| `alias_conflicts`, `resolution_ambiguities` | Short names with conflicting definitions, and mentions with several qualifying candidates |
| `lexical_seconds`, `resolution_seconds`, `persistence_seconds` | Time per stage, including failed attempts |

A row that fails is recorded in `failed_docs`. Any recoverable row failure gives the node status `CompletedWithErrors`,
even when every row fails. A deletion cleanup failure raises and fails the run. Write counts cover committed work.

## Examples

### Structure only

[`sample_flows/graph/lexical_graph.json`](../../../sample_flows/graph/lexical_graph.json) runs
`ingest_source -> extract_operator -> chunker -> graph_store` with the file backend:

```bash
source .venv/bin/activate
docling-pipelines --flow-file sample_flows/graph/lexical_graph.json --validate
docling-pipelines --flow-file sample_flows/graph/lexical_graph.json
```

Sections come from the `structure.headings` of each chunk. Chunks without headings are stored in order without
sections.

### Entities and facts

[`sample_flows/graph/semantic_graph.json`](../../../sample_flows/graph/semantic_graph.json) adds a knowledge extraction
step before the graph and a terminal `document_set`. It needs the `kg_extract` operator, a Neo4j server and an embedding
endpoint. A flow may hold at most one `kg_extract` node.

### Vector and graph in one document set

[`sample_flows/graph/dual_branch_vector_and_graph.json`](../../../sample_flows/graph/dual_branch_vector_and_graph.json)
branches the chunks into an embeddings and `vectordb` path and a `kg_extract` and `graph_store` path. A `merge` node
joins the two branches by columns on the document ID before `document_set`, so the set receives the IDs both branches
produced. It needs the `kg_extract` operator, OpenSearch and a Neo4j server. The data card of the set then lists both
stores, which [`GET /api/v1/document-sets/{set_id}/derivatives`](../../guides/DOCUMENT_SET_DATA_CARD.md#resolving-derivatives)
returns.

### Removing deleted documents

Documents that disappear from the source are removed from the graph only when the flow sets
`global_config.retain_deleted_docs` to `false` and runs incrementally (`force_ingest` is `false`). The operator removes
them before it looks at the input, so a run with no new documents still cleans the graph:

```json
{
  "global_config": {
    "force_ingest": false,
    "retain_deleted_docs": false
  }
}
```

If the cleanup fails, the soft-delete marks of the job are reverted and the run fails, so the next run tries again.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `The neo4j provider needs the Neo4j driver` | The `graph` extra is not installed | Install the extra, or use `provider: file` |
| `namespace must be a non-empty string without ':'` | Empty namespace, or a `:` in it | Use a plain name such as `sample-library` |
| `connection must be a label of letters, digits...` | The label has other characters, such as a URI | Put only a short label there; connection settings belong in `provider_config` |
| `Knowledge-graph input is incomplete` | Only some of the four KG columns reach the node | Pass all of `kg_entities`, `kg_facts`, `kg_aliases` and `kg_chunk_status`, or none |
| `embedding_provider must be one of` | KG columns are present but no embedding provider is set | Set `embedding_provider` and `embedding_model` |
| Document failed with `Extraction failed for at least one chunk` | An upstream chunk has status `failed` or is missing | Fix the extraction; the previous revision of the document stays in the graph |
| Document failed with `Embedding provider failed during entity resolution` | The embedding endpoint returned an error or an invalid vector | Check the endpoint and model; the document is not stored with name-only matching |
| `Cannot open the graph store` | The server cannot be reached or rejects the credentials | Check `uri`, `username` and the password reference |
| `Timed out waiting for the graph namespace lock` | Another writer of the same store in this process held the lock for five minutes | Check for a stuck run of another flow that writes the same file or namespace |
| Removing the extraction step leaves documents with no entities | A structure-only run replaces the whole document as supplied | Keep the extraction step, or accept that entities and facts of those documents are removed |

## Architecture

```mermaid
graph LR
    A[chunker] --> B[graph_store]
    X[kg_extract] -.-> B
    B --> C[Neo4j or file graph]
    B --> D[next operator]
```

Inside one store transaction the operator prepares the lexical rows, resolves entities against the namespace, and writes
the new revision and updated assignments. The completion stamp is written last. Chunk records retain the supplied
Docling structure, including native references and source locations.
Resolution looks only at mentions with the same normalized name. Every Unicode space counts as a space, and case is
folded. Each quote is embedded together with the entity name and type through the embedding port, and the pair score is
the highest cosine similarity across quote pairs. One candidate at or above `merge_above` merges, none starts a new
entity, and several give a separate entity marked as ambiguous. Assignments follow from the stored pairs, so they do not
depend on arrival order, and deleting a document needs no embeddings.

A scoped projection shows source-local evidence from the caller's trusted document sets. It joins identities through
support pairs whose two documents are visible at the granted revisions. Graph revisions use the trusted
`doc_id_hash` with a `content:` prefix. Rows with only a modification timestamp yield incomplete coverage.
