# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Regression tests for KG Extract bounded live progress writes and execution-panel aggregation."""

import json
import logging
from typing import Any
from unittest.mock import MagicMock, patch

import pyarrow as pa

from docpipe.core.constants.constants import DocpipeConstants, ExecutionStatus
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.job_management.adapters.config import JobManagementFactory, StorageBackend
from docpipe.core.job_management.application.services import NodeStatsAggregator
from docpipe.core.operators.extract.kg.kg_extract_operator import KGExtractOperator
from docpipe.utils.core.memmap_file_utils import write_chunks_to_file
from tests.unit.operators.extract.kg.fakes import (
    FixedClasses,
    ScriptedPort,
    chunk_numbers,
    keep_every_name,
)


def _doc_row(*, document_id: str, chunks: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": document_id,
        "name": f"{document_id}.pdf",
        "chunked_content": chunks,
    }


def _chunk(*, seq: int, text: str) -> dict[str, Any]:
    return {"chunk": text, "chunk_sequence_number": seq, "start_index": 0, "structure": None}


def _setup_job(*, node_id: str, batch_id: str | None = None, batch_num: int | None = None):
    factory = JobManagementFactory(storage_backend=StorageBackend.IN_MEMORY)
    service = factory.create_job_stats_service()
    service.start_tracking_job(
        job_id="job-kg",
        job_run_id="run-kg",
        flow_id="flow-kg",
        flow_name="kg-flow",
    )
    service.start_node_execution(
        job_run_id="run-kg",
        node_id=node_id,
        node_name="KG Extract",
        total_docs=["d1", "d2"],
        batch_id=batch_id,
        batch_num=batch_num,
    )
    return factory, service


class TestLiveProgressWrites:
    def test_distinguishes_attempted_chunks_from_verified_facts_while_running(self):
        """Mid-document semantic batches advance Chunks Attempted while Accepted Facts stays 0 until verified."""
        node_id = "node-kg-1"
        batch_id = "batch-kg-1"
        factory, service = _setup_job(node_id=node_id, batch_id=batch_id, batch_num=0)

        snapshots: list[tuple[str, dict[str, Any]]] = []

        def _capture(stage: str) -> None:
            job = service.get_job(job_run_id="run-kg", include_node_stats=True)
            assert job is not None
            inner = dict(job.node_stats[node_id].node_metadata["node_metadata"])
            snapshots.append((stage, inner))

        def extraction_handler(user: str) -> str:
            seqs = chunk_numbers(user)
            _capture(f"before_extract_{seqs}")
            lines = []
            for seq in seqs:
                if seq == 0:
                    # Doc 1 chunk 0: one fact that will pass and one with an invented quote that will be flagged.
                    lines.extend(
                        [
                            'ENTITY|e1|0|Acme Corp|company|"Acme Corp paid 100 USD."',
                            'FACT|f1|0|paid|Acme Corp paid 100 USD.|"Acme Corp paid 100 USD."',
                            "ROLE|f1|payer|e1",
                            "DETAIL|f1|amount|100 USD",
                            'FACT|f2|0|owes|Acme Corp owes 999 USD.|"missing quote"',
                            "ROLE|f2|debtor|e1",
                            "DETAIL|f2|amount|999 USD",
                        ]
                    )
                elif seq == 1:
                    lines.append(f"NONE|{seq}")
                else:
                    # Doc 2 chunk 0: another valid accepted fact.
                    lines.extend(
                        [
                            'ENTITY|e2|2|Beta Ltd|company|"Beta Ltd signed the deed."',
                            'FACT|f3|2|signed|Beta Ltd signed the deed.|"Beta Ltd signed the deed."',
                            "ROLE|f3|signer|e2",
                        ]
                    )
            return "\n".join(lines) + "\nEND\n"

        def admission_handler(user: str) -> str:
            _capture("during_admission")
            return keep_every_name(user)

        def card_handler(user: str) -> str:
            return "KIND|contract\nTITLE|Contract\nSUMMARY|Summary\nEND\n"

        port = ScriptedPort(
            extraction=extraction_handler,
            admission=admission_handler,
            card=card_handler,
        )
        operator = KGExtractOperator(
            config={
                "provider": "litellm",
                "model_name": "test-model",
                "batch_chars": 1,
                DocpipeConstants.JOB_RUN_ID: "run-kg",
                DocpipeConstants.NODE_ID: node_id,
                DocpipeConstants.NODE_NAME: "KG Extract",
                DocpipeConstants.BATCH_ID: batch_id,
            },
            inference_port=port,
            document_class_provider=FixedClasses(),
        )

        doc1 = _doc_row(
            document_id="d1",
            chunks=[
                _chunk(seq=0, text="Acme Corp paid 100 USD."),
                _chunk(seq=1, text="End of doc one."),
            ],
        )
        doc2 = _doc_row(
            document_id="d2",
            chunks=[
                _chunk(seq=2, text="Beta Ltd signed the deed."),
            ],
        )

        # Advance monotonic clock by 10s per call so every checkpoint triggers an update.
        ticks = iter(float(i * 10) for i in range(1, 50))
        with (
            patch("docpipe.core.operators.extract.kg.kg_extract_operator.get_default_factory", return_value=factory),
            patch(
                "docpipe.core.operators.extract.kg.kg_extract_operator.time.monotonic", side_effect=lambda: next(ticks)
            ),
        ):
            _, metadata = operator.transform(pa.Table.from_pylist([doc1, doc2]))

        # Before doc1 batch 0: 0 of 3 attempted, 0 accepted facts.
        start_snap = dict(snapshots[0][1])
        assert start_snap[OperatorConstants.Metadata.FIELD_CHUNKS_ATTEMPTED] == "0 of 3 (0.0%)"
        assert start_snap[OperatorConstants.Metadata.FIELD_ACCEPTED_FACTS] == 0

        # Before doc1 batch 1 (chunk 0 finished semantic extraction proposing f1 & f2, unverified):
        # 1 of 3 attempted, but Accepted Facts MUST still be 0!
        mid_doc1 = dict(snapshots[1][1])
        assert mid_doc1[OperatorConstants.Metadata.FIELD_CHUNKS_ATTEMPTED] == "1 of 3 (33.33%)"
        assert mid_doc1[OperatorConstants.Metadata.FIELD_ACCEPTED_FACTS] == 0

        # During doc1 admission (all 2 chunks of doc1 attempted, build_facts not yet run):
        # 2 of 3 attempted, Accepted Facts still 0!
        doc1_admit = dict(snapshots[2][1])
        assert doc1_admit[OperatorConstants.Metadata.FIELD_CHUNKS_ATTEMPTED] == "2 of 3 (66.67%)"
        assert doc1_admit[OperatorConstants.Metadata.FIELD_ACCEPTED_FACTS] == 0

        # Before doc2 extraction starts (doc1 verification finished: 1 accepted, 1 flagged):
        # Accepted Facts is now 1 (flagged fact f2 excluded).
        doc2_start = dict(snapshots[3][1])
        assert doc2_start[OperatorConstants.Metadata.FIELD_CHUNKS_ATTEMPTED] == "2 of 3 (66.67%)"
        assert doc2_start[OperatorConstants.Metadata.FIELD_ACCEPTED_FACTS] == 1

        # Transient kg_progress is never leaked in aggregated views, and final metadata carries final progress.
        for _, snap in snapshots:
            assert OperatorConstants.Metadata.KG_PROGRESS not in snap
        assert metadata[OperatorConstants.Metadata.KG_PROGRESS] == {
            "chunks_total": 3,
            "chunks_attempted": 3,
            "accepted_facts": 2,
        }

    def test_live_updates_are_time_bounded_and_exclude_content_and_secrets(self, caplog):
        """High chunk counts throttle job stats writes and never emit content or secrets."""
        node_id = "node-kg-bounded"
        credential_sample = "fixture-only-value"
        document_text = "Confidential invoice content line"
        written_payloads: list[dict[str, Any]] = []

        mock_tracker = MagicMock()
        mock_tracker.update_node_stats.side_effect = lambda **kw: written_payloads.append(kw["node_stats"])
        mock_factory = MagicMock()
        mock_factory.create_job_stats_service.return_value = mock_tracker

        port = ScriptedPort(extraction=lambda user: "".join(f"NONE|{n}\n" for n in chunk_numbers(user)) + "END\n")
        operator = KGExtractOperator(
            config={
                "provider": "litellm",
                "model_name": "test-model",
                "provider_config": {"api_key": credential_sample},
                "batch_chars": 1,
                DocpipeConstants.JOB_RUN_ID: "run-bounded",
                DocpipeConstants.NODE_ID: node_id,
                DocpipeConstants.NODE_NAME: "KG Extract",
            },
            inference_port=port,
            document_class_provider=FixedClasses(),
        )

        chunks = [_chunk(seq=i, text=f"{document_text} {i}") for i in range(10)]
        doc = _doc_row(document_id="d1", chunks=chunks)

        # Monotonic clock stays within the 5s window for all 10 chunks -> only the initial forced write runs.
        with (
            caplog.at_level(logging.INFO),
            patch(
                "docpipe.core.operators.extract.kg.kg_extract_operator.get_default_factory", return_value=mock_factory
            ),
            patch("docpipe.core.operators.extract.kg.kg_extract_operator.time.monotonic", return_value=100.0),
        ):
            operator.transform(pa.Table.from_pylist([doc]))

        assert len(written_payloads) == 1
        serialized = json.dumps(written_payloads[0])
        assert credential_sample not in serialized
        assert document_text not in serialized
        inner = written_payloads[0]["node_metadata"]["node_metadata"]["kg_progress"]
        assert set(inner) == {"chunks_total", "chunks_attempted", "accepted_facts"}
        assert all(isinstance(v, int) for v in inner.values())
        assert credential_sample not in caplog.text
        assert document_text not in caplog.text

    def test_live_progress_noops_without_job_context_and_survives_store_errors(self, caplog):
        """Missing job context makes zero factory calls; store failures warn without aborting extraction."""
        port = ScriptedPort(extraction=lambda user: "".join(f"NONE|{n}\n" for n in chunk_numbers(user)) + "END\n")
        doc = _doc_row(document_id="d1", chunks=[_chunk(seq=0, text="Plain text.")])

        # Case 1: no job_run_id / node_id -> zero factory calls.
        no_ctx_op = KGExtractOperator(
            config={"provider": "litellm", "model_name": "test-model"},
            inference_port=port,
            document_class_provider=FixedClasses(),
        )
        with patch("docpipe.core.operators.extract.kg.kg_extract_operator.get_default_factory") as get_factory:
            _, meta = no_ctx_op.transform(pa.Table.from_pylist([doc]))
        get_factory.assert_not_called()
        assert meta["node_status"] == ExecutionStatus.COMPLETED.value

        # Case 2: store raises -> swallowed with safe warning; extraction still succeeds.
        ctx_op = KGExtractOperator(
            config={
                "provider": "litellm",
                "model_name": "test-model",
                DocpipeConstants.JOB_RUN_ID: "run-err",
                DocpipeConstants.NODE_ID: "node-err",
            },
            inference_port=port,
            document_class_provider=FixedClasses(),
        )
        failing_factory = MagicMock()
        failing_factory.create_job_stats_service.side_effect = RuntimeError("db-password-leak-check")
        with (
            caplog.at_level(logging.WARNING),
            patch(
                "docpipe.core.operators.extract.kg.kg_extract_operator.get_default_factory",
                return_value=failing_factory,
            ),
        ):
            _, meta = ctx_op.transform(pa.Table.from_pylist([doc]))

        assert meta["node_status"] == ExecutionStatus.COMPLETED.value
        assert "db-password-leak-check" not in caplog.text

    def test_non_batch_aggregator_renders_live_kg_progress(self):
        """Non-micro-batched runs expose Chunks Attempted and Accepted Facts through NodeStatsAggregator."""
        factory, service = _setup_job(node_id="node-single", batch_id=None)
        service.update_node_stats(
            job_run_id="run-kg",
            node_id="node-single",
            node_stats={
                "node_metadata": {
                    "id": "node-single",
                    "operator": "KG Extract",
                    "node_metadata": {
                        "kg_progress": {
                            "chunks_total": 20,
                            "chunks_attempted": 5,
                            "accepted_facts": 3,
                        }
                    },
                }
            },
            batch_id=None,
        )

        aggregator = NodeStatsAggregator(job_stats_store=factory.create_job_stats_store())
        aggregated = aggregator.get_aggregated_node_stats(job_id="job-kg", job_run_id="run-kg")
        inner = aggregated["node-single"].node_metadata["node_metadata"]
        assert inner[OperatorConstants.Metadata.FIELD_CHUNKS_ATTEMPTED] == "5 of 20 (25.0%)"
        assert inner[OperatorConstants.Metadata.FIELD_ACCEPTED_FACTS] == 3
        assert OperatorConstants.Metadata.KG_PROGRESS not in inner

    def test_broken_row_with_invalid_chunks_does_not_skew_chunk_totals(self):
        """A broken row with duplicate chunk sequences advances attempted up to chunks_total cleanly."""
        port = ScriptedPort(extraction=lambda user: "".join(f"NONE|{n}\n" for n in chunk_numbers(user)) + "END\n")
        good = _doc_row(document_id="good", chunks=[_chunk(seq=0, text="Valid text.")])
        broken = _doc_row(
            document_id="broken",
            chunks=[_chunk(seq=0, text="Dup A."), _chunk(seq=0, text="Dup B.")],
        )
        operator = KGExtractOperator(
            config={"provider": "litellm", "model_name": "test-model"},
            inference_port=port,
            document_class_provider=FixedClasses(),
        )

        _, metadata = operator.transform(pa.Table.from_pylist([good, broken]))
        assert metadata[OperatorConstants.Metadata.KG_PROGRESS] == {
            "chunks_total": 3,
            "chunks_attempted": 3,
            "accepted_facts": 0,
        }

    def test_memmap_chunk_count_seeks_headers_without_decoding_payloads_twice(self, tmp_path):
        """Memmap total chunk counting uses 4-byte length headers and invokes yield_chunks_from_file once."""
        chunks = [_chunk(seq=0, text="Alpha"), _chunk(seq=1, text="Beta")]
        path = tmp_path / "chunks.bin"
        write_chunks_to_file(chunks, str(path))
        row = {
            "id": "memmap-doc",
            "name": "memmap-doc.pdf",
            "chunked_content": {"chunks_memmap_file": str(path)},
        }
        port = ScriptedPort(extraction=lambda user: "".join(f"NONE|{n}\n" for n in chunk_numbers(user)) + "END\n")
        operator = KGExtractOperator(
            config={"provider": "litellm", "model_name": "test-model"},
            inference_port=port,
            document_class_provider=FixedClasses(),
        )

        from docpipe.core.operators.extract.kg.application import document_input

        with patch.object(
            document_input,
            "yield_chunks_from_file",
            wraps=document_input.yield_chunks_from_file,
        ) as yield_spy:
            _, metadata = operator.transform(pa.Table.from_pylist([row]))

        yield_spy.assert_called_once_with(str(path))
        assert metadata[OperatorConstants.Metadata.KG_PROGRESS] == {
            "chunks_total": 2,
            "chunks_attempted": 2,
            "accepted_facts": 0,
        }
