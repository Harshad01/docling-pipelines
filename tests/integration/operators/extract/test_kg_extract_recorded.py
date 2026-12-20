# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""kg_extract on the recorded docling-serve results, then into graph_store on its file provider.

No live model is called: a scripted port answers. The recorded documents carry real chunk structure and content_json.
"""

import json
import subprocess
import sys
from unittest.mock import patch

import pyarrow as pa
import pytest

from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore
from docpipe.core.operators.storage.graph_store_operator import GraphStoreOperator
from tests.unit.operators.extract.kg.fakes import (
    ScriptedPort,
    headed_tables,
    keep_every_name,
    make_operator,
    none_for_every_chunk,
    run,
)
from tests.unit.operators.extract.kg.rows import recorded_row
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder

RECORDED = [
    "bill.pdf",
    "checklist.docx",
    "contract.pdf",
    "invoice.pdf",
    "page.html",
    "sales.pptx",
    "stock.xlsx",
    "table.pdf",
]
INVOICE_HEAD = "Customer Acme Trading Ltd"
INVOICE_ANSWER = (
    f'ENTITY|e1|0|Acme Trading Ltd|company|"{INVOICE_HEAD}"\n'
    f'FACT|f1|0|customer|Acme Trading Ltd is the customer.|"{INVOICE_HEAD}"\nROLE|f1|customer|e1\n'
    "NONE|1\nNONE|2\nEND\n"
)


def scripted_port() -> ScriptedPort:
    def extraction(user: str) -> str:
        return INVOICE_ANSWER if INVOICE_HEAD in user else none_for_every_chunk(user)

    return ScriptedPort(
        extraction=extraction,
        admission=keep_every_name,
        table_shape=headed_tables,
        card=lambda user: "KIND|invoice\nTITLE|Invoice\nSUMMARY|An invoice.\nEND\n",
    )


@pytest.mark.parametrize("name", RECORDED)
def test_every_recorded_document_extracts_without_failure_and_every_quote_is_in_its_chunk(name):
    row = recorded_row(name=name, allowed_users=["reader@example.com"])

    (out,), metadata = run(make_operator(scripted_port()), row)

    assert metadata["failed_docs_count"] == 0
    chunks = {chunk["chunk_sequence_number"]: chunk["chunk"] for chunk in out["chunked_content"]}
    assert [o["chunk_sequence_number"] for o in out["kg_chunk_status"]] == sorted(chunks)
    for fact in out["kg_facts"]:
        for evidence in fact["evidence"]:
            if fact["disposition"] == "accepted":
                text = chunks[evidence["chunk_sequence_number"]]
                assert text[evidence["quote_start"] : evidence["quote_end"]] == evidence["quote"]
    assert {o["status"] for o in out["kg_chunk_status"]} <= {"extracted", "empty"}


def test_the_invoice_combines_structure_and_model_facts_and_keeps_the_acl_column():
    row = recorded_row(name="invoice.pdf", allowed_users=["reader@example.com"])

    (out,), metadata = run(make_operator(scripted_port()), row)

    sources = {tuple(fact["sources"]) for fact in out["kg_facts"]}
    assert sources == {("structure",), ("open_llm",)}
    assert out["allowed_users"] == ["reader@example.com"]
    assert out["id"] == "invoice.pdf" and out["content_json"] == row["content_json"]
    assert [entity["name"] for entity in out["kg_entities"]] == ["Acme Trading Ltd"]
    customer = next(fact for fact in out["kg_facts"] if fact["sources"] == ["open_llm"])
    assert customer["anchor_kind"] == "entity" and customer["anchor_id"] == out["kg_entities"][0]["entity_id"]
    assert metadata["kg_extraction"]["calls"] == {"table_shape": 1, "extraction": 1, "admission": 1, "card": 1}
    assert any(
        source_ref.startswith("#/")
        for fact in out["kg_facts"]
        for e in fact["evidence"]
        for source_ref in e["source_refs"]
    )


def test_chunk_structure_and_page_grades_pass_through_and_no_quality_count_is_added():
    row = recorded_row(name="invoice.pdf")
    row["chunked_content"][0]["structure"]["low_grade"] = None
    port = ScriptedPort(
        extraction=none_for_every_chunk,
        admission=keep_every_name,
        table_shape=headed_tables,
        card=lambda user: "KIND|invoice\nEND\n",
    )

    (out,), metadata = run(make_operator(port), row)

    assert out["chunked_content"] == row["chunked_content"]
    assert "low_quality" not in json.dumps(metadata, default=str)
    assert out["kg_chunk_status"][0]["reason"] == "no facts found"


def test_the_operator_module_never_loads_a_graph_adapter_or_client():
    code = (
        "import sys\n"
        "import docpipe.core.operators.extract.kg.kg_extract_operator\n"
        "bad = [m for m in sys.modules if m.startswith('neo4j') or 'graph.adapters' in m]\n"
        "print(bad)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)

    assert done.stdout.strip().splitlines()[-1] == "[]"


class TestHandOffToGraphStore:
    @pytest.fixture
    def config(self, tmp_path):
        return {
            "provider": "file",
            "namespace": "library",
            "provider_config": {"storage_path": str(tmp_path / "graph.duckdb")},
            "embedding_provider": "litellm",
            "embedding_model": "model",
            "job_id": "job-1",
        }

    @pytest.fixture
    def no_deletions(self):
        with patch("docpipe.core.incremental_metadata.get_incremental_update_service") as service:
            service.return_value.get_soft_deleted_doc_ids.return_value = set()
            yield

    def publish(self, config, extracted: pa.Table):
        embedder = KeywordEmbedder(["Acme", "invoice"])
        with patch("docpipe.core.operators.storage.graph_store_operator.create_embedder", return_value=embedder):
            return GraphStoreOperator(config).transform(extracted)

    def stored(self, config):
        store = FileGraphStore(storage_path=config["provider_config"]["storage_path"], namespace="library")
        try:
            return store.read_documents()
        finally:
            store.close()

    def test_the_extracted_table_publishes_and_reads_back_with_its_entities_facts_and_chunks(
        self, config, no_deletions
    ):
        extracted = make_operator(scripted_port()).transform(
            pa.Table.from_pylist([recorded_row(name="invoice.pdf", allowed_users=["reader@example.com"])])
        )[0][0]

        tables, metadata = self.publish(config, extracted)

        assert tables[0].column_names == extracted.column_names
        assert metadata["documents_written"] == 1 and metadata["failed_docs_count"] == 0
        stored = self.stored(config)["invoice.pdf"]
        assert len(stored.chunks) == 3
        assert [entity["name"] for entity in stored.local_entities] == ["Acme Trading Ltd"]
        assert sorted(fact["statement"] for fact in stored.facts) == sorted(
            fact["statement"] for fact in extracted.to_pylist()[0]["kg_facts"]
        )

    def test_a_failed_extraction_leaves_the_stored_revision_untouched(self, config, no_deletions):
        good = make_operator(scripted_port()).transform(pa.Table.from_pylist([recorded_row(name="invoice.pdf")]))[0][0]
        self.publish(config, good)
        before = sorted(fact["statement"] for fact in self.stored(config)["invoice.pdf"].facts)
        failing = ScriptedPort(extraction=lambda user: "garbage", admission=keep_every_name, table_shape=headed_tables)
        broken = make_operator(failing).transform(pa.Table.from_pylist([recorded_row(name="invoice.pdf")]))[0][0]

        _, metadata = self.publish(config, broken)

        assert metadata["documents_written"] == 0 and metadata["failed_docs_count"] == 1
        assert sorted(fact["statement"] for fact in self.stored(config)["invoice.pdf"].facts) == before

    def test_one_handoff_publishes_the_good_document_and_leaves_the_failed_one_out(self, config, no_deletions):
        from tests.unit.operators.extract.kg.fakes import lease_row

        def extraction(user: str) -> str:
            return INVOICE_ANSWER if INVOICE_HEAD in user else "garbage"

        port = ScriptedPort(
            extraction=extraction,
            admission=keep_every_name,
            table_shape=headed_tables,
            card=lambda user: "KIND|invoice\nEND\n",
        )
        rows = [recorded_row(name="invoice.pdf"), {**lease_row(), "content_json": None}]
        extracted, extract_metadata = make_operator(port).transform(pa.Table.from_pylist(rows))

        _, metadata = self.publish(config, extracted[0])

        assert extract_metadata["failed_docs_count"] == 1
        assert metadata["documents_written"] == 1 and metadata["failed_docs_count"] == 1
        assert set(self.stored(config)) == {"invoice.pdf"}

    def test_roles_and_aliases_map_locally_and_the_flagged_fact_is_kept_as_flagged(self, config, no_deletions):
        from tests.unit.operators.extract.kg import prompt_examples as examples
        from tests.unit.operators.extract.kg.fakes import decide_names, lease_row

        port = ScriptedPort(
            extraction=lambda user: examples.LEASE_ANSWER,
            admission=decide_names(Lessor="DROP|label", Lessee="DROP|label"),
            card=lambda user: examples.CARD_ANSWER,
        )
        extracted = make_operator(port).transform(pa.Table.from_pylist([lease_row()]))[0][0]

        _, metadata = self.publish(config, extracted)

        stored = self.stored(config)["lease"]
        assert metadata["documents_written"] == 1
        assert {entity["name"] for entity in stored.local_entities} == {"Acme Corp", "TenantCo", "Unit 12"}
        assert {alias["short_name"] for alias in stored.aliases} == {"Lessor", "Lessee"}
        rent = next(fact for fact in stored.facts if fact["statement"].startswith("Acme Corp leases Unit 12"))
        assert json.loads(rent["attributes_json"])["literals"] == {"rent": "EUR 1,200 per month"}
        assert {role["role"] for role in stored.roles} >= {"lessor", "lessee", "leased unit", "party"}
        by_statement = {fact["statement"]: fact for fact in stored.facts}
        assert by_statement["TenantCo may not sublet Unit 12."]["disposition"] == "flagged"
        assert by_statement["This lease is made between Acme Corp and TenantCo."]["disposition"] == "accepted"
