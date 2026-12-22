# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Input rows: chunks, hints and the failures that stop only their own document."""

import json

import pytest

from docpipe.core.operators.extract.kg.application.document_input import InvalidDocumentError, read_document
from docpipe.utils.core.memmap_file_utils import write_chunks_to_file
from tests.unit.operators.extract.kg.rows import text_row, to_document


def test_valid_row_keeps_chunk_text_order_and_structure_unchanged():
    row = text_row(texts=["second", "first"])
    row["chunked_content"][0]["chunk_sequence_number"] = 1
    row["chunked_content"][1]["chunk_sequence_number"] = 0

    document = to_document(row=row)

    assert [(chunk.sequence, chunk.text) for chunk in document.chunks] == [(0, "first"), (1, "second")]
    assert document.content_json is None
    assert document.document_type is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda row: row.update(id=" "),
        lambda row: row.update(chunked_content=None),
        lambda row: row.update(chunked_content=[]),
        lambda row: row["chunked_content"][0].update(chunk="   "),
        lambda row: row["chunked_content"][0].update(chunk_sequence_number="0"),
        lambda row: row["chunked_content"][0].update(chunk_sequence_number=True),
        lambda row: row["chunked_content"][0].pop("start_index"),
        lambda row: row["chunked_content"][1].update(chunk_sequence_number=0),
        lambda row: row.update(chunked_content=[{"chunk_sequence_number": 0, "start_index": 0}]),
        lambda row: row.update(chunked_content=9),
        lambda row: row.update(chunked_content="plain text"),
        lambda row: row.update(chunked_content=[9]),
        lambda row: row["chunked_content"][0].update(structure="not a record"),
        lambda row: row["chunked_content"][0].update(structure={"headings": 3}),
        lambda row: row["chunked_content"][0].update(structure={"elements": 9}),
        lambda row: row["chunked_content"][0].update(structure={"regions": 9}),
        lambda row: row["chunked_content"][0].update(structure={"tables": [3]}),
    ],
)
def test_invalid_rows_fail_document_validation(mutate):
    row = text_row(texts=["one", "two"])
    mutate(row)

    with pytest.raises(InvalidDocumentError):
        to_document(row=row)


def test_memmap_and_inline_chunks_give_the_same_document(tmp_path):
    inline = text_row(texts=["alpha beta", "gamma"])
    path = tmp_path / "chunks.bin"
    write_chunks_to_file(inline["chunked_content"], str(path))
    from_file = {**inline, "chunked_content": {"chunks_memmap_file": str(path)}}

    assert to_document(row=from_file).chunks == to_document(row=inline).chunks


def test_unreadable_chunk_file_fails_only_that_document(tmp_path):
    row = {**text_row(texts=["x"]), "chunked_content": {"chunks_memmap_file": str(tmp_path / "missing.bin")}}

    with pytest.raises(InvalidDocumentError, match="Chunk file cannot be read"):
        to_document(row=row)


def test_entity_hints_are_the_text_values_of_the_upstream_column():
    row = text_row(texts=["x"])
    row["entities"] = json.dumps({"parties": [{"name": "Acme Corp", "id": 7}], "city": "Berlin", "x": ""})
    row["document_type"] = " lease "

    document = read_document(
        row=row, chunks_column="chunked_content", entities_column="entities", document_type_column="document_type"
    )

    assert document.entity_hints == ("Acme Corp", "Berlin")
    assert document.document_type == "lease"


def test_configured_column_names_are_used():
    row = text_row(texts=["x"])
    row["pieces"], row["kinds"] = row.pop("chunked_content"), "invoice"

    document = read_document(row=row, chunks_column="pieces", entities_column="entities", document_type_column="kinds")

    assert document.document_type == "invoice"
