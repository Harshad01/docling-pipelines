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

start_infra=false
start_vllm=false
for option in "$@"; do
  case "$option" in
    --infra) start_infra=true ;;
    --vllm) start_vllm=true ;;
    *) echo "Usage: $0 [--infra] [--vllm]"; exit 2 ;;
  esac
done

ports=(8086 3001 3010)
health_urls=(http://127.0.0.1:8086/health http://localhost:3001/health http://localhost:3010/ui/)
if "$start_vllm"; then
  : "${KG_VLLM_NAMESPACE:?Set KG_VLLM_NAMESPACE to the namespace hosting the vLLM services}"
  command -v oc >/dev/null 2>&1 && oc whoami >/dev/null 2>&1 ||
    { echo "Log in to the OpenShift cluster with oc before using --vllm."; exit 1; }
  ports+=(8011 8012)
  health_urls+=(http://127.0.0.1:8011/v1/models http://127.0.0.1:8012/v1/models)
fi

for port in "${ports[@]}"; do
  if lsof -tiTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $port is in use. Stop the process using it before launching validation."
    exit 1
  fi
done

if "$start_infra"; then
  if ! podman info >/dev/null 2>&1; then podman machine start; fi
  bash "$KG_EVAL_DIR/infra/up.sh"
fi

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

if "$start_vllm"; then
  oc port-forward --address 127.0.0.1 -n "$KG_VLLM_NAMESPACE" "svc/${KG_VLLM_GRANITE_SERVICE:-vllm-granite4-service}" 8011:8000 >"$logs/vllm-granite.log" 2>&1 &
  pids+=("$!")
  oc port-forward --address 127.0.0.1 -n "$KG_VLLM_NAMESPACE" "svc/${KG_VLLM_GPTOSS_SERVICE:-vllm-gptoss-service}" 8012:8000 >"$logs/vllm-gptoss.log" 2>&1 &
  pids+=("$!")
fi

python -m uvicorn docpipe.api.main:app --host 127.0.0.1 --port 8086 >"$logs/api.log" 2>&1 &
pids+=("$!")
(cd frontend && export NODE_ENV=development && exec ./node_modules/.bin/tsx server/server.ts) >"$logs/bff.log" 2>&1 &
pids+=("$!")
(cd frontend && exec ./node_modules/.bin/vite --host localhost --port 3010 --strictPort) >"$logs/ui.log" 2>&1 &
pids+=("$!")

for url in "${health_urls[@]}"; do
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
if "$start_vllm"; then
  echo "Granite vLLM: http://127.0.0.1:8011/v1"
  echo "GPT-OSS vLLM: http://127.0.0.1:8012/v1"
fi
echo "Logs: $logs"
while true; do
  for pid in "${pids[@]}"; do
    kill -0 "$pid" 2>/dev/null || { echo "A service exited. See $logs"; exit 1; }
  done
  sleep 2
done
