# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Native structure of recorded documents: JSON loading, ref resolution, regions, lead-ins, tables, checkboxes."""

import copy
import json

import pytest

from docpipe.core.operators.extract.kg.application.document_structure import (
    CODE_JSON_MISSING,
    CODE_JSON_UNLOADABLE,
    CODE_REF_UNRESOLVED,
    DocumentStructure,
    StructureError,
)
from tests.unit.operators.extract.kg.rows import recorded_row, text_row, to_document


def _structure(*, row):
    return DocumentStructure.load(document=to_document(row=row))


def test_text_only_document_has_no_structure_and_needs_no_json():
    structure = _structure(row=text_row(texts=["plain prose"]))

    assert not structure.structured
    assert structure.tables() == []
    assert structure.checkboxes() == []


def test_structured_row_without_json_fails_before_any_call():
    row = recorded_row(name="invoice.pdf")
    row["content_json"] = None

    with pytest.raises(StructureError) as error:
        _structure(row=row)

    assert error.value.code == CODE_JSON_MISSING


def test_structured_row_with_unloadable_json_fails():
    row = recorded_row(name="invoice.pdf")
    row["content_json"] = "{not json"

    with pytest.raises(StructureError) as error:
        _structure(row=row)

    assert error.value.code == CODE_JSON_UNLOADABLE


@pytest.mark.parametrize("ref", ["#/texts/999", "#/bogus/1"])
def test_unresolved_reference_names_chunk_and_ref_without_content(ref):
    row = recorded_row(name="invoice.pdf")
    row["chunked_content"][0]["structure"]["elements"][0]["ref"] = ref

    with pytest.raises(StructureError) as error:
        _structure(row=row)

    assert error.value.code == CODE_REF_UNRESOLVED
    assert f"chunk 0 ref {ref}" in str(error.value)


def test_region_missing_from_the_json_fails_the_document():
    row = recorded_row(name="invoice.pdf")
    row["chunked_content"][0]["structure"]["elements"][0]["region_ref"] = "#/groups/99"

    with pytest.raises(StructureError) as error:
        _structure(row=row)

    assert error.value.code == CODE_REF_UNRESOLVED


def test_json_that_breaks_docling_validation_is_unloadable():
    row = recorded_row(name="invoice.pdf")
    data = json.loads(row["content_json"])
    data["groups"] = []
    row["content_json"] = json.dumps(data)

    with pytest.raises(StructureError) as error:
        _structure(row=row)

    assert error.value.code == CODE_JSON_UNLOADABLE


def test_region_block_lists_every_element_of_the_region_with_its_text_and_position():
    structure = _structure(row=recorded_row(name="invoice.pdf"))
    chunk = to_document(row=recorded_row(name="invoice.pdf")).chunks[0]

    (region,) = structure.region_blocks(chunk=chunk)

    assert [(line.text, line.top, line.left) for line in region][:3] == [
        ("Invoice No.", 11, 10),
        ("Invoice Date INV-001", 14, 10),
        ("2025-03-14", 14, 34),
    ]
    assert len(region) == 6
    assert all(line.page == 1 for line in region)


def test_element_outside_a_region_is_not_listed():
    row = recorded_row(name="bill.pdf")
    structure = _structure(row=row)

    assert structure.region_blocks(chunk=to_document(row=row).chunks[0]) == []


def test_checkboxes_carry_their_option_text_and_state():
    structure = _structure(row=recorded_row(name="invoice.pdf"))

    assert [(box.text, box.checked) for box in structure.checkboxes()] == [("Paid", True), ("Overdue", False)]


def test_tables_are_distinct_in_document_order_with_their_cells_on_the_owning_chunk():
    structure = _structure(row=recorded_row(name="invoice.pdf"))

    (table,) = structure.tables()

    assert (table.ref, table.num_rows, table.owner_chunk, len(table.cells)) == ("#/tables/0", 4, 1, 14)


def test_list_continuing_from_an_earlier_chunk_gets_the_lead_in():
    row = recorded_row(name="checklist.docx", max_tokens=12)
    document = to_document(row=row)
    structure = DocumentStructure.load(document=document)

    lead_ins = [structure.lead_in(chunk=chunk) for chunk in document.chunks]

    assert any(lead_in and lead_in.endswith(":") for lead_in in lead_ins)
    own = next(chunk for chunk, lead in zip(document.chunks, lead_ins, strict=True) if lead is None and chunk.structure)
    assert structure.lead_in(chunk=own) is None


def test_chunk_of_only_document_index_elements_is_a_table_of_contents():
    row = recorded_row(name="bill.pdf")
    row["chunked_content"][0]["structure"]["elements"][0]["label"] = "document_index"
    document = to_document(row=row)

    assert DocumentStructure.load(document=document).is_table_of_contents(chunk=document.chunks[0])
    other = copy.deepcopy(row)
    other["chunked_content"][0]["structure"]["elements"].append(
        {**row["chunked_content"][0]["structure"]["elements"][0], "label": "text"}
    )
    other_document = to_document(row=other)
    assert not DocumentStructure.load(document=other_document).is_table_of_contents(chunk=other_document.chunks[0])
