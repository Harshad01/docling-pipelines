# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Measures real resolution and real DuckDB membership at the interim library-size bound against the deadline."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import pyarrow as pa

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardGraphResolution,
    DataCardJob,
    DataCardOperator,
    DataCardRun,
)
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_CALL_DEADLINE_SECONDS,
    MAX_LIBRARY_DOCUMENTS,
    MAX_LIBRARY_SETS,
    CallDeadline,
)
from docpipe.core.retrieval.application.graph_scope_builder import GraphScopeBuilder
from docpipe.storage import StorageFactory
from tests.unit.core.retrieval.application.fakes import CALLER, NAMESPACE, InMemoryAttachments

LIBRARY = "library-1"


class _CardSource(DataCardSourcePort):
    def __init__(self, *, set_ids: list[str]) -> None:
        self._set_ids = set_ids

    def get_card(self, *, document_set_id: str) -> DataCard:
        store = DataCardDerivativeStore(
            name="neo4j",
            path=NAMESPACE,
            resolution=DataCardGraphResolution(merge_above=0.88),
            retrievable=True,
        )
        operator = DataCardOperator(type="graph_store", node_id="graph", derivative_store=store)
        run = DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=[operator])
        details = DataCardFlowDetails(id="f1", jobs=[DataCardJob(id="j1", runs=[run])])
        return DataCard(propagate_source_acls=False, flows=[DataCardFlow(type="docpipe_flow", details=details)])

    def get_updated_at(self, *, document_set_id: str) -> datetime | None:
        return None

    def list_document_set_ids(self, *, library_id: str) -> list[str]:
        return list(self._set_ids)

    def is_shared_document_set(self, *, document_set_id: str) -> bool:
        return False


def test_library_at_the_size_bound_resolves_and_lists_well_inside_the_deadline(tmp_path: Path) -> None:
    storage = StorageFactory.create_table_storage(storage_type="duckdb", database_path=str(tmp_path / "sets.duckdb"))
    per_set = MAX_LIBRARY_DOCUMENTS // MAX_LIBRARY_SETS
    refs: dict[str, AttachmentRef] = {}
    for set_number in range(MAX_LIBRARY_SETS):
        table = pa.table(
            {
                "id": [f"doc-{set_number}-{n}" for n in range(per_set)],
                "doc_id_hash": [f"hash-{set_number}-{n}" for n in range(per_set)],
                "allowed_users": [["caller-1"]] * per_set,
                "chunked_content": [[{"chunk": "text " * 200, "chunk_sequence_number": 0}]] * per_set,
            }
        )
        storage.create_table(table_name=f"set_{set_number}", schema=table.schema)
        storage.upsert_data(table_name=f"set_{set_number}", data=table)
        refs[f"set-{set_number}"] = AttachmentRef(
            backend_type="duckdb", name=f"set_{set_number}", details={"table_name": f"set_{set_number}"}
        )
    builder = GraphScopeBuilder(
        resolver=DerivativeQueryService(source=_CardSource(set_ids=list(refs))),
        membership=DuckDBSourceReader(table_storage=storage, attachment_repository=InMemoryAttachments(refs=refs)),
        reserved_principals=frozenset(),
    )

    started = time.monotonic()
    envelope = builder.build(library_id=LIBRARY, caller=CALLER, deadline=CallDeadline.start())
    elapsed = time.monotonic() - started

    assert not envelope.incomplete
    assert sum(len(grant.documents) for grant in envelope.items[0].scope.grants) == MAX_LIBRARY_DOCUMENTS
    # Measured about 0.4 s locally; the assertion guards the bound against half of the 5-second deadline.
    assert elapsed < MAX_CALL_DEADLINE_SECONDS / 2
