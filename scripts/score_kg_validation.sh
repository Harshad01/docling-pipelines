#!/usr/bin/env bash
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT
set -euo pipefail
usage() { echo "Usage: $0 MANIFEST.json NEW_OUTPUT_DIR [--smoke]"; }
if [[ "${1:-}" == --help ]]; then usage; exit 0; fi
if [[ $# -lt 2 || $# -gt 3 ]]; then usage; exit 2; fi
root="$(cd "$(dirname "$0")/.." && pwd)"
source "$root/.venv/bin/activate"
eval_dir="${KG_EVAL_DIR:-$HOME/IBM-Workspace/kg-eval}"
[[ -d "$eval_dir/kg_eval" ]] || { echo "Set KG_EVAL_DIR to the kg-eval checkout."; exit 1; }
export PYTHONPATH="$root/src:$eval_dir"
export DOCPIPE_AUTH_ENABLED="${DOCPIPE_AUTH_ENABLED:-false}"
exec python "$root/scripts/score_kg_validation.py" "$@"
