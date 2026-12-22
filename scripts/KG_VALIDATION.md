# KG v2 validation

Run from the `validation/kg-v2` worktree. Install the Python project into `.venv` with the dev and graph extras and run `npm ci --prefix frontend` if the dependencies are missing.

## Start the UI and run a flow

Set `DOCPIPE_CONFIG_PATH` to your v2 YAML if you use a custom config. Keep the workspace storage paths separate from the old Phase 0 stack. Set model and store credentials through the shell environment.
Both scripts default to the reserved local principal on loopback. To exercise login, set `DOCPIPE_AUTH_ENABLED=true` and provide the configured JWT secret and auth settings.

```bash
./scripts/start_kg_validation.sh --infra
```

Use `--infra` to start Neo4j, Milvus, Ollama, and the model gateway through `kg-eval/infra/up.sh`. The launcher starts the v2 API, BFF, and Vite UI. The UI is at [localhost:3010/ui](http://localhost:3010/ui/) and the API is on port 8086. Ctrl+C stops the three local app processes. Omit `--infra` if the support services are already running.

To include the old review stack's vLLM services, log in to the OpenShift cluster with `oc`, set `KG_VLLM_NAMESPACE`, and add `--vllm`:

```bash
KG_VLLM_NAMESPACE=your-namespace ./scripts/start_kg_validation.sh --infra --vllm
```

The launcher forwards Granite to `http://127.0.0.1:8011/v1` and GPT-OSS to `http://127.0.0.1:8012/v1`. The LiteLLM gateway keeps port 8002. Override the service names with `KG_VLLM_GRANITE_SERVICE` and `KG_VLLM_GPTOSS_SERVICE` if your deployment uses different names. You can use `--vllm` by itself when infrastructure is already running. Ctrl+C also stops both forwards. To use one in a flow, point its OpenAI-compatible provider at that URL and select the model ID returned by the endpoint's `/v1/models` route.

For a graph ingestion smoke run, start from `sample_flows/graph/semantic_graph.json`. The KG v2 smoke flow below branches after chunking: its vector branch writes to the Milvus service started by `kg-eval/infra/up.sh`, and its graph branch writes to Neo4j. For the scoring library, use the same dual-sink topology with your pinned corpus, fresh namespace and collection, and connection settings. Enable Docling JSON output when the flow validator requires it. See the [retrieval configuration reference](../docs/reference/RETRIEVAL_CONFIG.md).

Run the flow on the pinned corpus and attach the terminal document sets to one document library. Record its library ID and the frozen graph and vector snapshot identifiers. Keep the graph, vector index, library membership, and source rows fixed for both arms. The smoke queries should be known to produce actual vector results and citable graph facts respectively.

## First overnight comparison

Create a local JSON manifest using this structure. Paths are relative to the manifest. The dataset is a directory in a format supported by `kg-eval`, with pinned questions and gold answers. Include hard cross-document and multi-hop questions, distractors, and unanswerable cases.

```json
{
  "config": "validation.yaml",
  "dataset": "/path/to/kg-eval/datasets/frozen-cohort",
  "library_id": "replace-with-v2-library-id",
  "snapshot_id": "replace-with-frozen-graph-and-vector-snapshot-identifiers",
  "membership": {"sets": 1, "documents": 190},
  "seed": 21,
  "limit": 10,
  "poll_timeout_seconds": 180,
  "vector_smoke_query": "replace-with-known-vector-lookup",
  "graph_smoke_query": "replace-with-known-graph-fact-lookup",
  "judge": {
    "base_url": "http://localhost:8002/v1",
    "model": "meta-llama/llama-3-3-70b-instruct"
  }
}
```

The v2 YAML must enable retrieval and the agent and configure the live models and stores. The judge's model name must match the identifier returned by its endpoint. Use `KG_EVAL_API_TOKEN` for the v2 API and `KG_EVAL_JUDGE_API_KEY` for the judge when authentication is enabled. Use `KG_EVAL_DIR` for a nondefault evaluator checkout.

Stop the UI launcher to free the local API port and file stores before each command. Keep shared services running.

```bash
./scripts/score_kg_validation.sh .scratch/matched.json .scratch/kg-smoke --smoke
nohup ./scripts/score_kg_validation.sh .scratch/matched.json .scratch/kg-overnight \
  > .scratch/kg-overnight.log 2>&1 < /dev/null &
```

Use a new output directory for each invocation. The runner starts one arm at a time, alternates arm order, and runs the same shuffled questions in each arm within a pair. Its only server config change between arms is `retrieval.agent.graph_tools`. Every arm runs a preflight query before scoring. Keep the computer awake and keep required VPN connections up overnight.

The report gives three paired runs per arm, answer and source scores, incomplete rates, timing, and reported tokens and calls. It flags wall time over two hours. Currency cost needs provider pricing and billing data. Raw artifacts can contain source text and are for local review. Review the answer and source scores before sharing the results.

## Single document smoke flow with direct watsonx.ai

The [dual-store smoke flow](../sample_flows/graph/kg_validation_neo4j.json) ingests one synthetic HTML agreement, converts it with Docling Serve to DocLang plus Docling JSON, preserves the table structure, and branches after chunking. DocLang is the primary content format; the JSON artifact supplies native structure to the KG extractor. The vector branch generates Ollama `nomic-embed-text` embeddings and writes to Milvus; the graph branch extracts facts with watsonx.ai and writes to Neo4j. It then records the document set in DuckDB.

Export these environment variables before starting the API:

- `WATSONX_API_KEY`
- `WATSONX_CONTAINER_ID` for the project ID
- `WATSONX_API_BASE_URL` for the Watsonx endpoint
- `NEO4J_PASSWORD`

The flow selects `openai/gpt-oss-120b`. Change `model_name` if your project serves a different model. Docling Serve at `http://localhost:5001` must return a DocLang artifact (v2 response). The sample uses Ollama's `nomic-embed-text` model and the Milvus pod on port 19530.

With Neo4j and Ollama already up, run `./scripts/start_kg_validation.sh`. From another terminal in this worktree, create the flow once through the local API:

```bash
curl --fail-with-body -sS -X POST http://localhost:8086/api/v1/flows \
  -H 'Content-Type: application/json' \
  --data-binary @sample_flows/graph/kg_validation_neo4j.json
```

In the UI, open `kg-v2-vector-and-graph-smoke` and run it. Open the resulting **KG v2 Vector and Graph Smoke** document set to check its document and graph derivative. For graph chat, attach that set to a library and configure server retrieval separately, using `retrieval.graph_stores.neo4j.default` for its graph connection. Configure Milvus under `retrieval.vector_stores` when enabling vector retrieval.

The Milvus branch maps the source `id` to `document_id`, separate from the chunk primary key, so retrieval can cite the document. Use a fresh collection when adding that mapping to an existing flow.
