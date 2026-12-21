# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Run paired graph retrieval evaluations against a single frozen v2 library."""

import argparse
import copy
import hashlib
import json
import os
import random
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import mean, stdev
from urllib.parse import quote
from urllib.request import Request, urlopen

import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://localhost:8086"
SEARCH = "/v2/retrieval/agent/search"
CITATION_GROUP = re.compile(r"\[((?:doc|chunk):[^\]]+)\]")


def request(path, *, body=None, timeout=5):
    """Call the local v2 API with the same credentials in both arms."""
    headers = {"Content-Type": "application/json"}
    if token := os.environ.get("KG_EVAL_API_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(BASE + path, data=data, headers=headers), timeout=timeout) as response:
        return response.status, json.load(response)


@contextmanager
def serve(*, config, graph_tools, log_path, config_dir):
    """Start one arm on the same port and close it before reopening local stores."""
    config = copy.deepcopy(config)
    config["retrieval"]["agent"]["graph_tools"] = graph_tools
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", dir=config_dir) as settings, log_path.open("w") as log:
        yaml.safe_dump(config, settings)
        settings.flush()
        env = dict(os.environ, DOCPIPE_CONFIG_PATH=settings.name, BFF_URL="http://localhost:3001")
        command = [sys.executable, "-m", "uvicorn", "docpipe.api.main:app", "--host", "127.0.0.1", "--port", "8086"]
        with subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT) as process:
            try:
                for _ in range(60):
                    if process.poll() is not None:
                        break
                    try:
                        if request("/health", timeout=1)[0] == 200:
                            break
                    except OSError:
                        pass
                    time.sleep(1)
                else:
                    raise RuntimeError(f"API did not become ready. See {log_path}")
                if process.poll() is not None:
                    raise RuntimeError(f"API exited. See {log_path}")
                yield
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


def answer(question, *, manifest):
    """Submit once and poll until terminal, retaining queue time in the wall clock."""
    body = {
        "document_library_id": manifest["library_id"],
        "query": question,
        "search_config": {"limit": manifest["limit"]},
    }
    deadline = time.monotonic() + manifest["poll_timeout_seconds"]
    status, reply = request(SEARCH, body=body)
    if status != 202 or reply["status"] != "pending":
        raise ValueError("Unexpected submit response")
    query_id = reply["query_id"]
    while (remaining := deadline - time.monotonic()) > 0:
        status, reply = request(f"{SEARCH}/result/{quote(query_id, safe='')}", timeout=min(5, remaining))
        if status == 200 and reply["request_id"] == query_id:
            return reply
        if status != 202 or reply != {"query_id": query_id, "status": "pending"}:
            raise ValueError("Unexpected poll response")
        time.sleep(min(0.5, remaining))
    raise TimeoutError("Agent did not finish before the polling deadline")


def cited_sources(reply):
    """Give the judge only returned excerpts cited by the answer."""
    citations = set()
    for group in CITATION_GROUP.findall(reply.get("generated_text") or ""):
        kind = group.split(":", 1)[0]
        citations.update(part if ":" in part else f"{kind}:{part}" for part in map(str.strip, group.split(",")))
    sources = []
    for result in reply["results"]:
        for hit in result["data"]:
            if hit["text"] and f"doc:{hit['document_id']}" in citations:
                sources.append({"document_id": hit["document_id"], "text": hit["text"]})
    for fact in reply["additional_info"].get("graph_evidence", []):
        for item in fact["evidence"]:
            doc_id, sequence = item["document_id"], item["chunk_sequence_number"]
            if citations & {f"doc:{doc_id}", f"chunk:{doc_id}:{sequence}"}:
                sources.append({"document_id": doc_id, "chunk": sequence, "text": item["source_text"]})
    return sources


def preflight(manifest, *, graph_tools):
    """Reject an empty baseline or a graph arm that cannot retrieve graph evidence."""
    reply = answer(manifest["graph_smoke_query" if graph_tools else "vector_smoke_query"], manifest=manifest)
    info = reply["additional_info"]
    if reply["status"] == "error":
        raise RuntimeError("Preflight returned an agent error")
    if graph_tools:
        if not info.get("graph_evidence"):
            raise RuntimeError(
                "Graph smoke query returned no graph evidence. Check the repaired store and its library bindings."
            )
    elif "graph_evidence" in info or not any(r["data"] for r in reply["results"]):
        raise RuntimeError("Baseline smoke query did not produce real vector results with graph tools off")
    return reply


def run_questions(questions, *, manifest, judge, destination):
    from kg_eval.scoring import score
    from kg_eval.types import Answer

    rows = []
    with destination.open("x") as log:
        for question in questions:
            started = time.monotonic()
            row = {"question_id": question.id, "answer_score": 0, "source_supported": False, "grounded_score": 0}
            try:
                reply = answer(question.text, manifest=manifest)
                row.update(raw=reply, status=reply["status"])
                if reply["status"] != "error":
                    row.update(
                        score(question, Answer(reply["generated_text"] or "", cited_sources(reply), reply), judge)
                    )
            except Exception as exc:
                row.update(error=type(exc).__name__)
            row["wall_seconds"] = round(time.monotonic() - started, 3)
            print(json.dumps(row), file=log, flush=True)
            rows.append(row)
    return rows


def summarize(rows):
    budgets = [row.get("raw", {}).get("additional_info", {}).get("agent_budget", {}) for row in rows]
    return {
        "questions": len(rows),
        "answer_score": mean(row["answer_score"] for row in rows),
        "source_support_rate": mean(row["source_supported"] for row in rows),
        "grounded_score": mean(row["grounded_score"] for row in rows),
        "incomplete_rate": mean(row.get("status") != "success" or "error" in row for row in rows),
        "errors": sum("error" in row or row.get("status") == "error" for row in rows),
        "wall_seconds": sum(row["wall_seconds"] for row in rows),
        "mean_execution_ms": mean(times)
        if (times := [row["raw"]["execution_time"] for row in rows if "raw" in row])
        else None,
        **{
            key: sum(budget.get(key, 0) for budget in budgets)
            for key in ("input_tokens", "output_tokens", "llm_calls", "tool_calls")
        },
    }


def main():
    from kg_eval.datasets import load_dataset
    from kg_eval.scoring import Judge

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    config_path = (args.manifest.parent / manifest["config"]).resolve()
    config = yaml.safe_load(config_path.read_bytes())
    if config["retrieval"].get("enabled") is not True or config["retrieval"]["agent"].get("enabled") is not True:
        parser.error("Enable retrieval and the agent in the v2 config")
    if (
        not manifest["snapshot_id"]
        or not 1 <= manifest["membership"]["sets"] <= 20
        or not 1 <= manifest["membership"]["documents"] <= 2000
    ):
        parser.error("Record the frozen snapshot and its membership within the v2 limits")
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 8086)) == 0:
            parser.error("Stop the validation UI launcher first so scoring can use port 8086")
    dataset = load_dataset((args.manifest.parent / manifest["dataset"]).resolve())
    judge = Judge(manifest["judge"], [config["retrieval"]["llm"]["model_id"]])
    os.umask(0o077)
    args.output.mkdir(parents=True, exist_ok=False)
    provenance = {
        "manifest": manifest,
        "dataset_manifest": dataset.manifest,
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
    }
    (args.output / "inputs.json").write_text(json.dumps(provenance, indent=2))
    summaries = {"off": [], "on": []}
    started = time.monotonic()
    with tempfile.TemporaryDirectory(dir=args.output) as config_dir:
        for run in range(1, 2 if args.smoke else 4):
            questions = list(dataset.questions)
            random.Random(manifest["seed"] + run).shuffle(questions)
            for arm in ("off", "on") if run % 2 else ("on", "off"):
                stem = args.output / f"run-{run}-{arm}"
                print(f"Run {run}, graph {arm}", flush=True)
                with serve(
                    config=config, graph_tools=arm == "on", log_path=stem.with_suffix(".log"), config_dir=config_dir
                ):
                    smoke = preflight(manifest, graph_tools=arm == "on")
                    stem.with_suffix(".smoke.json").write_text(json.dumps(smoke))
                    if not args.smoke:
                        offset = len(judge.calls)
                        try:
                            rows = run_questions(
                                questions, manifest=manifest, judge=judge, destination=stem.with_suffix(".jsonl")
                            )
                            summaries[arm].append(summarize(rows))
                        finally:
                            stem.with_suffix(".judge.json").write_text(json.dumps(judge.calls[offset:]))
    if args.smoke:
        return 0
    deltas = {}
    for key in ("answer_score", "source_support_rate", "grounded_score", "incomplete_rate", "wall_seconds"):
        differences = [
            enabled[key] - disabled[key] for enabled, disabled in zip(summaries["on"], summaries["off"], strict=True)
        ]
        deltas[key] = {"mean": mean(differences), "stdev": stdev(differences), "runs": differences}
    elapsed = time.monotonic() - started
    report = {
        "runs": summaries,
        "graph_on_minus_off": deltas,
        "wall_seconds": elapsed,
        "over_two_hours": elapsed > 7200,
        "currency_cost": None,
    }
    (args.output / "report.json").write_text(json.dumps(report, indent=2))
    return int(any(row["errors"] for arm in summaries.values() for row in arm))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    sys.exit(main())
