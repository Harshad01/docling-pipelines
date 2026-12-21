#!/usr/bin/env bash
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(dirname "$0")/.."
export KG_EVAL_DIR="${KG_EVAL_DIR:-$HOME/IBM-Workspace/kg-eval}"
export DOCPIPE_CONFIG_PATH="${DOCPIPE_CONFIG_PATH:-$PWD/docling-pipelines-config.yaml}"
[[ -f "$DOCPIPE_CONFIG_PATH" ]] || { echo "Set DOCPIPE_CONFIG_PATH to an existing YAML config."; exit 1; }
export DOCPIPE_CONFIG_PATH="$(cd "$(dirname "$DOCPIPE_CONFIG_PATH")" && pwd)/$(basename "$DOCPIPE_CONFIG_PATH")"
export PYTHONPATH="$PWD/src"
export BACKEND_API_URL=http://localhost:8086 BFF_URL=http://localhost:3001 BFF_PORT=3001
export CORS_ORIGINS="${CORS_ORIGINS:-http://localhost:3010}"
export DOCPIPE_AUTH_ENABLED="${DOCPIPE_AUTH_ENABLED:-false}"

opensearch_responds() {
  local status
  status="$(curl -s --max-time 3 -o /dev/null -w '%{http_code}' "$opensearch_url/")"
  [[ "$status" == 200 || "$status" == 401 || "$status" == 403 ]]
}

start_opensearch() {
  local opensearch_url="${KG_VALIDATION_OPENSEARCH_URL:-http://localhost:9200}"
  opensearch_url="${opensearch_url%/}"
  if opensearch_responds; then
    echo "OpenSearch is responding at $opensearch_url"
    return
  fi
  if [[ "$opensearch_url" != http://localhost:9200 ]]; then
    echo "Configured OpenSearch endpoint is unavailable: $opensearch_url"
    return 1
  fi
  if podman container exists opensearch-node; then
    podman start opensearch-node
  else
    : "${OPENSEARCH_PASSWORD:?Set OPENSEARCH_PASSWORD to create the local OpenSearch service}"
    export OPENSEARCH_PASSWORD
    podman compose -f deployments/docker/docker-compose.opensearch.yml up -d opensearch-node
  fi
  for (( attempt=0; attempt<60; attempt++ )); do
    if opensearch_responds; then
      echo "OpenSearch is responding at $opensearch_url"
      return
    fi
    sleep 2
  done
  echo "OpenSearch startup timed out. Check podman logs opensearch-node."
  return 1
}

case "${1:-}" in
  --infra)
    if ! podman info >/dev/null 2>&1; then podman machine start; fi
    bash "$KG_EVAL_DIR/infra/up.sh"
    start_opensearch
    ;;
  "") ;;
  *) echo "Usage: $0 [--infra]"; exit 2 ;;
esac

for port in 8086 3001 3010; do
  if lsof -tiTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $port is in use. Stop the process using it before launching validation."
    exit 1
  fi
done

source .venv/bin/activate
python -c 'import uvicorn, docpipe'
[[ -x frontend/node_modules/.bin/tsx ]] || { echo "Run npm ci --prefix frontend first."; exit 1; }
mkdir -p .scratch
logs="$(mktemp -d "$PWD/.scratch/kg-ui.XXXXXX")"
pids=()
cleanup() { if (( ${#pids[@]} )); then kill "${pids[@]}" 2>/dev/null || true; fi; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

python -m uvicorn docpipe.api.main:app --host 127.0.0.1 --port 8086 >"$logs/api.log" 2>&1 &
pids+=("$!")
(cd frontend && export NODE_ENV=development && exec ./node_modules/.bin/tsx server/server.ts) >"$logs/bff.log" 2>&1 &
pids+=("$!")
(cd frontend && exec ./node_modules/.bin/vite --host localhost --port 3010 --strictPort) >"$logs/ui.log" 2>&1 &
pids+=("$!")

for url in http://127.0.0.1:8086/health http://localhost:3001/health http://localhost:3010/ui/; do
  for (( attempt=0; attempt<90; attempt++ )); do
    if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then break; fi
    for pid in "${pids[@]}"; do
      kill -0 "$pid" 2>/dev/null || { echo "Startup failed. See $logs"; exit 1; }
    done
    sleep 1
  done
  (( attempt < 90 )) || { echo "Timed out waiting for $url. See $logs"; exit 1; }
done
echo "UI: http://localhost:3010/ui/"
echo "API: http://localhost:8086/docs"
echo "Logs: $logs"
while true; do
  for pid in "${pids[@]}"; do
    kill -0 "$pid" 2>/dev/null || { echo "A service exited. See $logs"; exit 1; }
  done
  sleep 2
done
