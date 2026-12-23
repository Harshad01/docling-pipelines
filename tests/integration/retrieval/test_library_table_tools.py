# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The table tools over a real DuckDB document set with known answers.

Two invoices come from the same seller, one spells a header differently, two rows tie for the highest gross
worth, one document has no table and one belongs to somebody else.
"""

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.assets.document_sets.adapters.duckdb.source_reader import DuckDBSourceReader
from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.agent_tool import AgentTool, ToolOutcome
from docpipe.core.retrieval.agent.baseline_tools import BaselineTools
from docpipe.core.retrieval.application.library_cards import LibraryCards
from docpipe.core.retrieval.application.library_population import LibraryPopulationReader
from docpipe.core.retrieval.application.library_tables import LibraryTableSource
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest
from docpipe.storage import StorageFactory
from tests.unit.core.retrieval.application.fakes import InMemoryAttachments
from tests.unit.core.retrieval.application.table_fakes import grid
from tests.unit.core.retrieval.vector_fakes import (
    CALLER,
    LOCAL_PRINCIPAL,
    FakeEmbedder,
    FakeResolver,
    FakeSearcher,
    allowlist,
    connections,
    derivative,
)

COLUMNS = ["Description", "Net worth", "Gross worth"]
SUMMARY_COLUMNS = ["", "Net worth", "Gross worth"]
RESERVED = frozenset({LOCAL_PRINCIPAL})

Lines = list[list[str]]


def document(document_id: str, *tables: dict[str, Any], text: str = "Invoice", users: list[str]) -> dict[str, Any]:
    chunk = {"chunk": text, "chunk_sequence_number": 0, "structure": {"tables": list(tables), "pages": []}}
    return {
        "id": document_id,
        "name": f"{document_id}.pdf",
        "doc_id_hash": f"hash-{document_id}",
        "allowed_users": users,
        "chunked_content": [chunk],
        "kg_document_card": {"kind": text, "title": f"{text} {document_id}", "summary": None},
    }


def invoice(document_id: str, lines: Lines, *, header: list[str] = COLUMNS, users: list[str]) -> dict[str, Any]:
    summary = grid(header=SUMMARY_COLUMNS, rows=[["10%", "1,00", "1,10"], ["Total", "$ 1,00", "$ 1,10"]])
    return document(document_id, grid(header=header, rows=lines), summary, users=users)


@pytest.fixture
def tools(tmp_path: Path) -> dict[str, AgentTool]:
    listed = [CALLER, "bob"]
    rows = [
        invoice("seller-a-1", [["Marble table", "1 000,00", "1 100,00"], ["Lamp", "10,00", "11,00"]], users=listed),
        invoice("seller-a-2", [["Oak desk", "1 000,00", "1 100,00"]], users=listed),
        invoice(
            "seller-b-1",
            [["Chair", "20,50", "22,55"], ["Free gift", "", ""]],
            header=["Description", "Networth", "Gross worth"],
            users=listed,
        ),
        document("contract", text="Contract", users=listed),
        invoice("not-yours", [["Yacht", "9 000,00", "9 900,00"]], users=["bob"]),
    ]
    storage = StorageFactory.create_table_storage(storage_type="duckdb", database_path=str(tmp_path / "sets.duckdb"))
    # The writer stores an empty table list next to filled ones, so the schema comes from a filled row.
    schema = pa.Table.from_pylist(rows[:1]).schema
    data = pa.Table.from_pylist(rows, schema=schema)
    storage.create_table(table_name="invoices", schema=schema)
    storage.upsert_data(table_name="invoices", data=data)
    reference = AttachmentRef(backend_type="duckdb", name="invoices", details={"table_name": "invoices"})
    reader = DuckDBSourceReader(
        table_storage=storage, attachment_repository=InMemoryAttachments(refs={"set-1": reference})
    )
    resolver = FakeResolver(derivative(protected=True))
    source = LibraryTableSource(
        population=LibraryPopulationReader(resolver=resolver, membership=reader, reserved_principals=RESERVED),
        reader=reader,
        reserved_principals=RESERVED,
        max_result_chars=400,
    )
    retriever = VectorRetriever(
        resolver=resolver,
        connections=connections(),
        allowlist=allowlist(),
        embedder=FakeEmbedder(),
        searchers={"opensearch": FakeSearcher()},
    )
    request = AgentRunRequest(owner=CALLER, document_library_id="lib-1", query="q", limit=3)
    tables = source.open_run(library_id="lib-1", caller=CALLER)
    cards = LibraryCards(reader=reader, tables=tables, max_result_chars=2_000)
    built = BaselineTools.build(retriever=retriever, request=request, tables=tables, cards=cards)
    return {tool.name: tool for tool in built}


def run(tool: AgentTool, **arguments: Any) -> ToolOutcome:
    return tool.run(raw_arguments=arguments, deadline=CallDeadline.start())


@pytest.fixture
def line_table(tools) -> str:
    _, *layouts = run(tools["list_tables"]).items
    return next(layout["table_id"] for layout in layouts if layout["columns"][0] == "Description")


def test_the_count_covers_every_readable_document_with_and_without_tables(tools):
    assert run(tools["describe_library"]).items[0] == {"library_document_count": 4}


def test_the_kinds_and_the_list_come_from_the_stored_cards(tools):
    overview = run(tools["describe_library"]).items[-1]
    contracts = run(tools["list_documents"], kind="contract", words="contract.pdf")

    assert overview["kinds"] == [{"kind": "Invoice", "documents": 3}, {"kind": "Contract", "documents": 1}]
    assert [item["title"] for item in contracts.items[1:-1]] == ["Contract contract"]
    assert contracts.incomplete is False


def test_the_line_tables_of_all_invoices_are_one_layout(tools):
    outcome = run(tools["list_tables"])

    assert outcome.items[0] == {"layouts_total": 2, "tables_without_header": 0}
    assert [(item["columns"][0], item["rows"], item["documents"]) for item in outcome.items[1:]] == [
        ("column 1", 6, 3),
        ("Description", 5, 3),
    ]
    assert outcome.incomplete is False


def test_the_highest_gross_worth_is_held_by_both_tied_rows(tools, line_table):
    outcome = run(tools["calculate_table_column"], table_id=line_table, column="Gross worth", operation="maximum")

    _, value, *holders = outcome.items
    assert (value["value"], value["tied_rows"]) == ("1100.00", 2)
    assert [(item["document_id"], item["row"]["Description"]) for item in holders] == [
        ("seller-a-1", "Marble table"),
        ("seller-a-2", "Oak desk"),
    ]


def test_the_total_net_worth_joins_both_header_spellings(tools, line_table):
    outcome = run(tools["calculate_table_column"], table_id=line_table, column="Net worth", operation="sum")

    assert (outcome.items[0]["rows_used"], outcome.items[0]["rows_without_number"]) == (4, 1)
    assert outcome.items[1]["value"] == "2030.50"
    assert outcome.incomplete is False


def test_chosen_rows_of_two_documents_are_added_exactly(tools, line_table):
    offset: int | None = 0
    row_ids: dict[str, str] = {}
    while offset is not None:
        _, *items, last = run(tools["read_table_rows"], table_id=line_table, offset=offset).items
        row_ids |= {row[0]: row_id for item in items for row_id, row in item["rows"].items()}
        offset = last["next_offset"]

    outcome = run(
        tools["calculate_table_column"],
        table_id=line_table,
        column="Net worth",
        operation="sum",
        row_ids=[row_ids["Lamp"], row_ids["Chair"]],
    )

    assert (outcome.items[1]["value"], outcome.items[1]["documents"]) == ("30.50", 2)


def test_following_the_pages_returns_every_row_once(tools, line_table):
    descriptions: list[str] = []
    pages = 0
    offset: int | None = 0
    while offset is not None:
        _, *items, last = run(tools["read_table_rows"], table_id=line_table, offset=offset).items
        descriptions += [row[0] for item in items for row in item["rows"].values()]
        offset = last["next_offset"]
        pages += 1

    assert pages > 1
    assert sorted(descriptions) == ["Chair", "Free gift", "Lamp", "Marble table", "Oak desk"]
