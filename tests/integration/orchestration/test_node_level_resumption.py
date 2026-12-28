# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
Integration test for node-level resumption of failed documents.

Flow: ingest_source -> noop -> noop2

Run 1: the second node raises, so every document fails at that node.
Run 2 (same job_id): the documents resume at the failing node with the saved
output of the first node as input, instead of being re-ingested.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

_FIXTURES_DIR = Path(__file__).parents[2] / "fixtures" / "customer_support_docs"
_FAILING_NODE_NAME = "failing_node"
# The failing node is identified by this distinctive sleep_sec value.
_FAILING_MARKER = 2


def _records(*, job_id: str) -> dict:
    """Return the resumption records of a job keyed by document id, read from the key-value storage."""
    from docpipe.core.orchestration.models.resumption_plan import ResumptionRecord
    from docpipe.storage.file_system.key_value_file_system_storage import KeyValueFileSystemStorage
    from docpipe.utils.infrastructure.filesystem import get_data_path

    storage = KeyValueFileSystemStorage(base_dir=get_data_path())
    records = (ResumptionRecord.model_validate(d) for d in storage.list_records(collection=f"{job_id}/resumption"))
    return {record.doc_id: record for record in records}


def _make_flow(
    *,
    docs_path: str,
    job_id: str,
    max_retry_attempts: int,
    enable_failed_doc_resumption: bool = True,
) -> dict:
    return {
        "flow_name": "integration-node-level-resumption",
        "flow_id": str(uuid.uuid4()),
        "job_id": job_id,
        "global_config": {
            "doc_column": "content",
            "data_storage_type": "local",
            "enable_micro_batching": False,
            "enable_failed_doc_resumption": enable_failed_doc_resumption,
            "max_retry_attempts": max_retry_attempts,
        },
        "flow": [
            {
                "type": "ingest_source",
                "name": "ingest",
                "config": {
                    "provider": "filesystem",
                    "provider_config": {"paths": [docs_path]},
                    "include_filter": "txt",
                    "max_files": 3,
                },
            },
            {"type": "noop", "name": "first_node", "depends_on": ["ingest"], "config": {"sleep_sec": 0}},
            {
                "type": "noop",
                "name": _FAILING_NODE_NAME,
                "depends_on": ["first_node"],
                "config": {"sleep_sec": _FAILING_MARKER},
            },
        ],
    }


@pytest.mark.integration
class TestNodeLevelResumption:
    @pytest.fixture(autouse=True)
    def _isolated_storage(self, tmp_path, monkeypatch):
        if not _FIXTURES_DIR.exists():
            pytest.skip(f"Fixture directory not found: {_FIXTURES_DIR}")
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path / "data"))
        monkeypatch.chdir(tmp_path)

    @staticmethod
    def _patch_noop(*, monkeypatch, fail: dict) -> None:
        from docpipe.core.operators.functional.noop import NOOPOperator

        original_transform = NOOPOperator.transform

        def _patched(self, table):
            is_failing_node = self.sleep == _FAILING_MARKER
            self.sleep = 0
            if is_failing_node and fail["enabled"]:
                msg = "simulated failure"
                raise RuntimeError(msg)
            return original_transform(self, table)

        monkeypatch.setattr(NOOPOperator, "transform", _patched)

    @staticmethod
    def _record_input_sizes(*, monkeypatch) -> list[int]:
        """Collect the number of rows of every non-empty input of the resumed node."""
        from docpipe.core.operators.functional.noop import NOOPOperator

        sizes: list[int] = []
        patched_transform = NOOPOperator.transform

        def _recording(self, table):
            if self.sleep == _FAILING_MARKER and table.num_rows:
                sizes.append(table.num_rows)
            return patched_transform(self, table)

        monkeypatch.setattr(NOOPOperator, "transform", _recording)
        return sizes

    @staticmethod
    def _run(*, flow_def: dict, job_id: str) -> None:
        from docpipe.lib.docpipe_flow_manager import DocpipeFlowManager

        DocpipeFlowManager(
            flow_def=flow_def, job_id=job_id, enable_execution_reporter=False, configure_logging=False
        ).execute()

    def test_failed_documents_resume_at_failed_node(self, monkeypatch):
        job_id = str(uuid.uuid4())
        fail = {"enabled": True}
        self._patch_noop(monkeypatch=monkeypatch, fail=fail)
        flow_def = _make_flow(docs_path=str(_FIXTURES_DIR), job_id=job_id, max_retry_attempts=3)

        # Run 1: the second noop node raises for the whole batch.
        with pytest.raises(Exception):  # noqa: B017
            self._run(flow_def=flow_def, job_id=job_id)

        records = _records(job_id=job_id)
        assert records, "failed documents must have resumption records after run 1"
        failed_nodes = [node for record in records.values() for node in record.failed_nodes]
        assert all(len(record.failed_nodes) == 1 for record in records.values())
        assert all(node.failure_count == 1 for node in failed_nodes)
        assert all(node.job_run_id for node in failed_nodes)
        assert all("simulated failure" in node.error_message for node in failed_nodes)

        # Run 2: same job, failure cleared. Documents resume at the failed node.
        fail["enabled"] = False
        self._run(flow_def=flow_def, job_id=job_id)

        remaining = _records(job_id=job_id)
        assert not remaining, "resumption state must be cleared after documents complete"

    def test_documents_are_exhausted_after_max_retries(self, monkeypatch):
        job_id = str(uuid.uuid4())
        self._patch_noop(monkeypatch=monkeypatch, fail={"enabled": True})
        # max_retry_attempts=1 -> 1 initial attempt + 1 retry = 2 attempts.
        flow_def = _make_flow(docs_path=str(_FIXTURES_DIR), job_id=job_id, max_retry_attempts=1)

        with pytest.raises(Exception):  # noqa: B017
            self._run(flow_def=flow_def, job_id=job_id)
        first_run_ids = set(_records(job_id=job_id))
        assert first_run_ids

        # Run 2 resumes the same documents at the failing node (max_files only caps fresh documents).
        with pytest.raises(Exception):  # noqa: B017
            self._run(flow_def=flow_def, job_id=job_id)

        records = _records(job_id=job_id)
        for doc_id in first_run_ids:
            assert records[doc_id].exhausted
            (node,) = records[doc_id].failed_nodes
            assert node.failure_count == 2
            assert "simulated failure" in node.error_message

    def test_all_documents_resume_on_one_branch(self, monkeypatch, tmp_path):
        job_id = str(uuid.uuid4())
        fail = {"enabled": True}
        self._patch_noop(monkeypatch=monkeypatch, fail=fail)
        documents = tmp_path / "documents"
        documents.mkdir()
        for index in range(3):
            (documents / f"doc_{index}.txt").write_text(f"Document {index}")
        flow_def = _make_flow(docs_path=str(documents), job_id=job_id, max_retry_attempts=3)
        flow_def["global_config"]["enable_micro_batching"] = True
        flow_def["flow"][2:2] = [
            {
                "type": "branching",
                "name": "split",
                "depends_on": ["first_node"],
                "config": {"branches": {"sibling": {}, "retry": {}}},
            },
            {"type": "noop", "name": "sibling_node", "depends_on": ["split.sibling"], "config": {"sleep_sec": 0}},
        ]
        flow_def["flow"][-1]["depends_on"] = ["split.retry"]
        flow_def["flow"].append(
            {
                "type": "merge",
                "name": "join",
                "depends_on": ["sibling_node", _FAILING_NODE_NAME],
                "config": {
                    "merge_type": "columns",
                    "column_option": "inner_join",
                    "input_links": [{"link_name": "sibling_node"}, {"link_name": _FAILING_NODE_NAME}],
                },
            }
        )

        with pytest.raises(Exception):  # noqa: B017
            self._run(flow_def=flow_def, job_id=job_id)
        assert len(_records(job_id=job_id)) == 3

        fail["enabled"] = False
        self._run(flow_def=flow_def, job_id=job_id)
        assert not _records(job_id=job_id)

    @pytest.mark.parametrize("fresh_documents", [0, 2])
    def test_resumed_documents_are_split_into_micro_batches(self, monkeypatch, tmp_path, fresh_documents):
        job_id = str(uuid.uuid4())
        fail = {"enabled": True}
        self._patch_noop(monkeypatch=monkeypatch, fail=fail)
        documents = tmp_path / "documents"
        documents.mkdir()
        for index in range(5):
            (documents / f"doc_{index}.txt").write_text(f"Document {index}")
        flow_def = _make_flow(docs_path=str(documents), job_id=job_id, max_retry_attempts=3)
        flow_def["global_config"].update(enable_micro_batching=True, micro_batch_size=2, continue_on_batch_failure=True)
        flow_def["flow"][0]["config"]["max_files"] = 10

        with pytest.raises(Exception):  # noqa: B017
            self._run(flow_def=flow_def, job_id=job_id)
        assert len(_records(job_id=job_id)) == 5

        fail["enabled"] = False
        for index in range(fresh_documents):
            (documents / f"fresh_{index}.txt").write_text(f"Fresh document {index}")
        input_sizes = self._record_input_sizes(monkeypatch=monkeypatch)
        self._run(flow_def=flow_def, job_id=job_id)

        assert sum(input_sizes) == 5 + fresh_documents
        assert max(input_sizes) <= 2
        assert not _records(job_id=job_id)

    def test_node_after_a_resumed_node_does_not_replay_its_old_input(self, monkeypatch, tmp_path):
        """The first failing node passes its failed rows on, so the node after it fails for the same documents."""
        from docpipe.core.operators.functional.noop import NOOPOperator

        job_id = str(uuid.uuid4())
        fail = {"enabled": True}
        last_marker = _FAILING_MARKER + 1
        last_node_inputs: list[list[str]] = []
        original_transform = NOOPOperator.transform

        def _report_failed_rows(self, table):
            marker, self.sleep = self.sleep, 0
            tables, metadata = original_transform(self, table)
            if marker == last_marker:
                last_node_inputs.append(table["id"].to_pylist())
            if marker in (_FAILING_MARKER, last_marker) and fail["enabled"]:
                for doc_id in table["id"].to_pylist():
                    self.record_failed_document(metadata=metadata, doc_id=doc_id, doc_name="", reason="simulated")
            return tables, metadata

        monkeypatch.setattr(NOOPOperator, "transform", _report_failed_rows)
        documents = tmp_path / "documents"
        documents.mkdir()
        for index in range(3):
            (documents / f"doc_{index}.txt").write_text(f"Document {index}")
        flow_def = _make_flow(docs_path=str(documents), job_id=job_id, max_retry_attempts=3)
        flow_def["flow"].append(
            {
                "type": "noop",
                "name": "last_node",
                "depends_on": [_FAILING_NODE_NAME],
                "config": {"sleep_sec": last_marker},
            }
        )

        self._run(flow_def=flow_def, job_id=job_id)
        records = _records(job_id=job_id)
        assert len(records) == 3
        assert all(len(record.failed_nodes) == 2 for record in records.values())

        fail["enabled"] = False
        last_node_inputs.clear()
        self._run(flow_def=flow_def, job_id=job_id)

        (doc_ids,) = last_node_inputs
        assert sorted(doc_ids) == sorted(records)
        assert not _records(job_id=job_id)

    def test_resumption_disabled_when_flag_is_false(self, monkeypatch):
        job_id = str(uuid.uuid4())
        fail = {"enabled": True}
        self._patch_noop(monkeypatch=monkeypatch, fail=fail)
        flow_def = _make_flow(
            docs_path=str(_FIXTURES_DIR),
            job_id=job_id,
            max_retry_attempts=3,
            enable_failed_doc_resumption=False,
        )

        with pytest.raises(Exception):  # noqa: B017
            self._run(flow_def=flow_def, job_id=job_id)

        records = _records(job_id=job_id)
        assert not records, "no resumption records should be created when enable_failed_doc_resumption is False"
