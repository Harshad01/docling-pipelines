# KG v2 validation

Run from the `validation/kg-v2` worktree. Install the Python project into `.venv` with the dev and graph extras and run `npm ci --prefix frontend` if the dependencies are missing.

## Start the UI and run a flow

Set `DOCPIPE_CONFIG_PATH` to your v2 YAML if you use a custom config. Keep the workspace storage paths separate from the old Phase 0 stack. Set model and store credentials through the shell environment.
Both scripts default to the reserved local principal on loopback. To exercise login, set `DOCPIPE_AUTH_ENABLED=true` and provide the configured JWT secret and auth settings.

```bash
./scripts/start_kg_validation.sh --infra
```

Use `--infra` to start Neo4j, Milvus, Ollama, and the model gateway through `kg-eval/infra/up.sh`. It also starts OpenSearch on port 9200 when needed. Export `OPENSEARCH_PASSWORD` before the first local OpenSearch start. If you use another OpenSearch endpoint, set `KG_VALIDATION_OPENSEARCH_URL` to check it and configure the same endpoint in the v2 YAML. The launcher starts the v2 API, BFF, and Vite UI. The UI is at [localhost:3010/ui](http://localhost:3010/ui/) and the API is on port 8086. Ctrl+C stops the three local app processes. Omit `--infra` if the support services are already running.

For a graph ingestion smoke run, start from `sample_flows/graph/semantic_graph.json`. For the scoring library, use a flow with both a graph and an OpenSearch vector sink, such as the topology in `sample_flows/graph/dual_branch_vector_and_graph.json`. Before running it, set your corpus path, extraction model, embedding model, a fresh namespace and vector index, and connection settings. Enable Docling JSON output when the flow validator requires it. The sample graph connection label `analytics` needs a matching server entry. See the [retrieval configuration reference](../docs/reference/RETRIEVAL_CONFIG.md).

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
