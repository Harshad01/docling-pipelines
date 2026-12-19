# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Input validation of one document row, before anything is written."""

import json
from dataclasses import replace

import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.operators.graph.application.document_reader import InvalidDocumentError, read_document
from docpipe.utils.core.memmap_file_utils import write_chunks_to_file
from tests.unit.operators.storage.graph_store.graph_documents import (
    ENVELOPE,
    alias,
    chunks,
    document_row,
    entity,
    evidence,
    fact,
)


def invalid(row, *, message: str, semantic: bool = True) -> None:
    with pytest.raises(InvalidDocumentError, match=message):
        read_document(row=row, semantic=semantic)


class TestIdentityAndChunks:
    @pytest.mark.parametrize("modified_time", [0, 1_700_000_000])
    def test_ingest_timestamp_is_not_an_exact_revision(self, modified_time):
        row = document_row("d1", modified_time=modified_time, semantic=False)
        del row["doc_id_hash"]

        assert read_document(row=row, semantic=False).source_revision is None

    def test_a_lexical_row_reads_with_its_revision_and_users(self):
        row = document_row("d1", ("a", "b"), allowed_users=["ann"], modified_time=7, semantic=False)

        document = read_document(row=row, semantic=False)

        assert (document.document_id, document.source_revision, document.allowed_users) == (
            "d1",
            f"content:{row['doc_id_hash']}",
            ("ann",),
        )
        assert [chunk.sequence for chunk in document.chunks] == [0, 1]
        assert document.semantic is False

    @pytest.mark.parametrize("bad_id", [None, "", "   "])
    def test_an_empty_id_is_rejected(self, bad_id):
        invalid({**document_row("d1", semantic=False), "id": bad_id}, message="Document id", semantic=False)

    def test_a_row_without_chunks_is_rejected(self):
        invalid({**document_row("d1", semantic=False), "chunked_content": None}, message="no chunks", semantic=False)

    def test_duplicate_chunk_sequences_are_rejected(self):
        row = document_row("d1", ("a", "b"), semantic=False)
        row["chunked_content"][1]["chunk_sequence_number"] = 0

        invalid(row, message="Duplicate chunk", semantic=False)

    def test_a_chunk_file_reads_like_the_inline_list(self, tmp_path):
        inline = document_row("d1", ("a", "b"), headings=[["H"], ["H", "T"]], semantic=False)
        path = tmp_path / "chunks.bin"
        write_chunks_to_file(inline["chunked_content"], str(path))
        from_file = {**inline, "chunked_content": {DocpipeConstants.CHUNKS_MEMMAP_FILE: str(path)}}

        assert read_document(row=from_file, semantic=False) == read_document(row=inline, semantic=False)

    def test_an_unreadable_chunk_file_fails_the_document(self, tmp_path):
        row = {
            **document_row("d1", semantic=False),
            "chunked_content": {DocpipeConstants.CHUNKS_MEMMAP_FILE: str(tmp_path / "missing.bin")},
        }

        invalid(row, message="Chunk file cannot be read", semantic=False)


class TestChunkStatus:
    @pytest.mark.parametrize("status", ["failed", "pending", "unknown"])
    def test_a_chunk_that_did_not_extract_fails_the_document(self, status):
        invalid(document_row("d1", statuses=[status]), message="Extraction failed")

    def test_empty_chunks_are_fine(self):
        assert read_document(row=document_row("d1", statuses=["empty"]), semantic=True).semantic is True

    def test_status_must_cover_every_chunk_exactly_once(self):
        row = document_row("d1", ("a", "b"))
        row["kg_chunk_status"] = row["kg_chunk_status"][:1]

        invalid(row, message="cover every chunk")

    @pytest.mark.parametrize("column", ["kg_entities", "kg_facts", "kg_aliases", "kg_chunk_status"])
    def test_a_null_semantic_value_is_rejected(self, column):
        invalid({**document_row("d1"), column: None}, message="no value")


class TestFacts:
    @pytest.mark.parametrize("kind", ["unknown", "document"])
    def test_accepted_fact_rejects_an_invalid_anchor(self, kind):
        """Every accepted fact SHALL be grounded to a current chunk and anchored to an entity or its document."""
        row = document_row("d1", facts=[fact("d1", "f1", "x", anchor_kind=kind, anchor_id="absent")])

        invalid(row, message="anchor")

    def test_semantic_fields_cannot_be_null(self):
        """The sink SHALL consume the producer's fixed Arrow records below, in the stated field order."""
        proposal = fact("d1", "f1", "x")
        proposal["predicate"] = None

        invalid(document_row("d1", facts=[proposal]), message="predicate")

    def entities(self):
        return [entity("d1", "e1", "Acme Corp", "Acme Corp")]

    def test_a_valid_fact_reads_with_its_roles(self):
        row = document_row(
            "d1", entities=self.entities(), facts=[fact("d1", "f1", "Acme signs", roles=[("party", "e1")])]
        )

        document = read_document(row=row, semantic=True)

        assert document.facts[0].roles == (("party", "e1"),)
        assert document.facts[0].accepted is True

    def test_a_dangling_role_is_rejected(self):
        invalid(document_row("d1", facts=[fact("d1", "f1", "x", roles=[("party", "nope")])]), message="role")

    def test_a_dangling_anchor_is_rejected(self):
        row = document_row("d1", facts=[fact("d1", "f1", "x", anchor_kind="entity", anchor_id="nope")])

        invalid(row, message="anchor")

    def test_an_accepted_fact_needs_located_evidence(self):
        row = document_row("d1", facts=[fact("d1", "f1", "x", evidence_items=[evidence("d1", 0, "x", located=False)])])

        invalid(row, message="located evidence")

    def test_a_flagged_fact_may_have_unlocated_evidence(self):
        row = document_row(
            "d1",
            facts=[
                fact("d1", "f1", "x", disposition="flagged", evidence_items=[evidence("d1", 0, "x", located=False)])
            ],
        )

        assert read_document(row=row, semantic=True).facts[0].accepted is False

    def test_evidence_must_name_this_document_and_an_existing_chunk(self):
        invalid(
            document_row("d1", facts=[fact("d1", "f1", "x", evidence_items=[evidence("other", 0, "x")])]),
            message="another document",
        )
        invalid(
            document_row("d1", facts=[fact("d1", "f1", "x", evidence_items=[evidence("d1", 5, "x")])]),
            message="chunk that does not exist",
        )

    def test_duplicate_fact_ids_and_statements_are_rejected(self):
        invalid(document_row("d1", facts=[fact("d1", "f1", "one"), fact("d1", "f1", "two")]), message="ids")
        invalid(
            document_row("d1", facts=[fact("d1", "f1", "Same  text"), fact("d1", "f2", "same text")]), message="same"
        )

    @pytest.mark.parametrize(
        "attributes",
        [json.dumps({"literals": {}}), json.dumps({"literals": {}, "time": None, "diagnostics": {}, "extra": 1}), "[1"],
    )
    def test_the_attribute_envelope_must_have_exactly_the_agreed_keys(self, attributes):
        invalid(document_row("d1", facts=[fact("d1", "f1", "x", attributes=attributes)]), message="ttributes")

    def test_literals_named_like_envelope_keys_stay_inside_literals(self):
        literals = {"time": "literal", "rejected_roles": [], "value_checks": 1, "diagnostics": "literal"}
        attributes = json.dumps({"literals": literals, "time": "2024-01-01", "diagnostics": {"code": 1}})

        document = read_document(
            row=document_row("d1", facts=[fact("d1", "f1", "x", attributes=attributes)]), semantic=True
        )

        assert json.loads(document.facts[0].attributes_json)["literals"] == literals
        assert ENVELOPE != attributes


class TestAliases:
    def test_an_alias_needs_its_target_and_both_names_in_the_quote(self):
        entities = [entity("d1", "e1", "Acme Corporation", "Acme Corporation (Acme)")]

        good = document_row(
            "d1", entities=entities, aliases=[alias("d1", "e1", "Acme", "Acme Corporation", "Acme Corporation (Acme)")]
        )
        assert len(read_document(row=good, semantic=True).aliases) == 1
        invalid(
            document_row(
                "d1",
                entities=entities,
                aliases=[alias("d1", "nope", "Acme", "Acme Corporation", "Acme Corporation (Acme)")],
            ),
            message="entity that does not exist",
        )
        invalid(
            document_row("d1", entities=entities, aliases=[alias("d1", "e1", "Acme", "Acme Corporation", "unrelated")]),
            message="both names",
        )

    def test_a_flagged_alias_may_have_no_target(self):
        row = document_row("d1", aliases=[alias("d1", None, "Zed", "Zed Holdings", "Zed", disposition="flagged")])

        assert read_document(row=row, semantic=True).aliases[0].entity_id is None

    def test_entity_ids_must_be_unique(self):
        row = document_row("d1", entities=[entity("d1", "e1", "A", "A"), entity("d1", "e1", "B", "B")])

        invalid(row, message="Entity ids")


def test_chunk_headings_are_carried_without_copying_text():
    document = read_document(row=document_row("d1", ("a",), headings=[["H", "T"]], semantic=False), semantic=False)

    assert replace(document).chunks[0].headings == ("H", "T")
    assert chunks("a")[0]["chunk"] == "a"
