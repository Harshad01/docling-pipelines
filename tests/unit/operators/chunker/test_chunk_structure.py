# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""`ChunkStructure`: what a chunk's `structure` holds, from hand-built and recorded Docling documents."""

import time

import pyarrow as pa
import pytest
from docling_core.types.doc import (
    BoundingBox,
    ContentLayer,
    CoordOrigin,
    DocItemLabel,
    DoclingDocument,
    GroupLabel,
    ProvenanceItem,
    RefItem,
    Size,
    TableCell,
    TableData,
)

from docpipe.core.operators.functional.chunk_structure import CHUNK_STRUCTURE_TYPE, ChunkStructure
from tests.fixtures.docling_structure import load_document
from tests.fixtures.docling_structure.chunking import structures_of
from tests.fixtures.docling_structure.structure_to_text import SOURCE, chunked_row


def _prov(*, page: int, left: float = 10, top: float = 20, right: float = 110, bottom: float = 40) -> ProvenanceItem:
    box = BoundingBox(l=left, t=top, r=right, b=bottom, coord_origin=CoordOrigin.TOPLEFT)
    return ProvenanceItem(page_no=page, bbox=box, charspan=(0, 1))


def _document(*, pages: int = 1) -> DoclingDocument:
    document = DoclingDocument(name="doc")
    for page_no in range(1, pages + 1):
        document.add_page(page_no=page_no, size=Size(width=612, height=792))
    return document


def _cell(
    *, text: str, rows: tuple[int, int], cols: tuple[int, int], column_header=False, row_header=False, section=False
) -> TableCell:
    return TableCell(
        text=text,
        start_row_offset_idx=rows[0],
        end_row_offset_idx=rows[1],
        start_col_offset_idx=cols[0],
        end_col_offset_idx=cols[1],
        row_span=rows[1] - rows[0],
        col_span=cols[1] - cols[0],
        column_header=column_header,
        row_header=row_header,
        row_section=section,
    )


def _table(*, document: DoclingDocument, cells: list[TableCell], rows: int, cols: int, label=DocItemLabel.TABLE):
    data = TableData(table_cells=cells, num_rows=rows, num_cols=cols)
    return document.add_table(data=data, prov=_prov(page=1), label=label)


def _cell_by_text(*, structure: dict, text: str) -> dict:
    cells = [cell for table in structure["tables"] for cell in table["cells"] if cell["text"] == text]
    assert len(cells) == 1, f"expected one cell {text!r}, got {len(cells)}"
    return cells[0]


@pytest.mark.unit
class TestHeadingsElementsAndProvenance:
    def test_heading_path_is_outermost_first(self):
        document = _document()
        document.add_heading("2 Terms", level=1, prov=_prov(page=1))
        document.add_heading("2.1 Fees", level=2, prov=_prov(page=1))
        document.add_text(label=DocItemLabel.TEXT, text="Fees are due monthly.", prov=_prov(page=1))

        structures = structures_of(document=document)

        assert structures[-1]["headings"] == ["2 Terms", "2.1 Fees"]

    def test_elements_are_in_reading_order_with_ref_and_label(self):
        document = _document()
        document.add_heading("Title", level=1, prov=_prov(page=1))
        document.add_text(label=DocItemLabel.TEXT, text="first", prov=_prov(page=1))
        document.add_text(label=DocItemLabel.TEXT, text="second", prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        assert [(e["ref"], e["label"]) for e in structure["elements"]] == [
            ("#/texts/1", "text"),
            ("#/texts/2", "text"),
        ]
        for element in structure["elements"]:
            assert document.texts[int(element["ref"].rsplit("/", 1)[1])].self_ref == element["ref"]

    def test_provenance_keeps_the_page_box_exactly(self):
        document = _document(pages=2)
        document.add_text(
            label=DocItemLabel.TEXT,
            text="on page two",
            prov=_prov(page=2, left=72.5, top=100.25, right=300, bottom=130),
        )

        (structure,) = structures_of(document=document)

        assert structure["elements"][0]["provenance"] == [
            {"page_no": 2, "l": 72.5, "t": 100.25, "r": 300.0, "b": 130.0, "coord_origin": "TOPLEFT"}
        ]
        assert structure["pages"] == [
            {
                "page_no": 2,
                "width": 612.0,
                "height": 792.0,
                "mean_grade": None,
                "low_grade": None,
                "mean_score": None,
                "low_score": None,
            }
        ]

    def test_element_without_provenance_has_empty_provenance_and_no_page(self):
        document = _document()
        document.add_text(label=DocItemLabel.TEXT, text="no box")

        (structure,) = structures_of(document=document)

        assert structure["elements"][0]["provenance"] == []
        assert structure["pages"] == []

    def test_every_structure_fits_the_fixed_type(self):
        document = _document()
        document.add_heading("H", level=1, prov=_prov(page=1))
        _table(document=document, cells=[_cell(text="a", rows=(0, 1), cols=(0, 1))], rows=1, cols=1)

        structures = structures_of(document=document)

        pa.array(structures, type=CHUNK_STRUCTURE_TYPE)


@pytest.mark.unit
class TestTables:
    @staticmethod
    def _long_table(*, document: DoclingDocument, rows: int = 30):
        cells = [_cell(text="Name", rows=(0, 1), cols=(0, 1), column_header=True)]
        cells += [_cell(text=f"row {n} has several words in it", rows=(n, n + 1), cols=(0, 1)) for n in range(1, rows)]
        return _table(document=document, cells=cells, rows=rows, cols=1)

    def test_table_split_over_chunks_has_its_entry_on_the_first_chunk_only(self):
        document = _document()
        table = self._long_table(document=document)

        structures = structures_of(document=document, max_tokens=40)

        holding_refs = [[e["ref"] for e in structure["elements"]] for structure in structures]
        assert len(structures) >= 3
        assert all(table.self_ref in refs for refs in holding_refs)
        entries = [structure["tables"] for structure in structures]
        assert [len(tables) for tables in entries] == [1] + [0] * (len(structures) - 1)
        assert entries[0][0]["ref"] == table.self_ref
        assert entries[0][0]["num_rows"] == 30

    def test_table_of_contents_gets_no_table_entry(self):
        document = _document()
        index = _table(
            document=document,
            cells=[_cell(text="1 Intro ..... 3", rows=(0, 1), cols=(0, 1))],
            rows=1,
            cols=1,
            label=DocItemLabel.DOCUMENT_INDEX,
        )

        (structure,) = structures_of(document=document)

        assert [(e["ref"], e["label"]) for e in structure["elements"]] == [(index.self_ref, "document_index")]
        assert structure["tables"] == []

    def test_caption_is_carried_and_missing_caption_is_null(self):
        document = _document()
        caption = document.add_text(label=DocItemLabel.CAPTION, text="Table 1: Fees", prov=_prov(page=1))
        data = TableData(table_cells=[_cell(text="a", rows=(0, 1), cols=(0, 1))], num_rows=1, num_cols=1)
        document.add_table(data=data, caption=caption, prov=_prov(page=1))
        bare = _document()
        _table(document=bare, cells=[_cell(text="a", rows=(0, 1), cols=(0, 1))], rows=1, cols=1)

        (captioned,) = structures_of(document=document)
        (uncaptioned,) = structures_of(document=bare)

        assert captioned["tables"][0]["caption"] == "Table 1: Fees"
        assert uncaptioned["tables"][0]["caption"] is None

    def test_merged_cell_is_listed_once_with_its_full_range(self):
        document = _document()
        cells = [
            _cell(text="head", rows=(0, 1), cols=(0, 1), column_header=True),
            _cell(text="head 2", rows=(0, 1), cols=(1, 2), column_header=True),
            _cell(text="tall", rows=(1, 3), cols=(1, 2)),
            _cell(text="a", rows=(1, 2), cols=(0, 1)),
            _cell(text="b", rows=(2, 3), cols=(0, 1)),
        ]
        _table(document=document, cells=cells, rows=3, cols=2)

        (structure,) = structures_of(document=document)

        merged = [cell for cell in structure["tables"][0]["cells"] if cell["text"] == "tall"]
        assert len(merged) == 1
        assert (merged[0]["start_row"], merged[0]["end_row"], merged[0]["start_col"], merged[0]["end_col"]) == (
            1,
            3,
            1,
            2,
        )
        assert len(structure["tables"][0]["cells"]) == len(cells)

    def test_multi_row_column_headers_and_row_headers_build_the_paths(self):
        document = _document()
        cells = [
            _cell(text="", rows=(0, 2), cols=(0, 1), column_header=True),
            _cell(text="2024", rows=(0, 1), cols=(1, 3), column_header=True),
            _cell(text="Q1", rows=(1, 2), cols=(1, 2), column_header=True),
            _cell(text="Q2", rows=(1, 2), cols=(2, 3), column_header=True),
            _cell(text="Revenue", rows=(2, 3), cols=(0, 1), row_header=True),
            _cell(text="100", rows=(2, 3), cols=(1, 2)),
            _cell(text="110", rows=(2, 3), cols=(2, 3)),
        ]
        _table(document=document, cells=cells, rows=3, cols=3)

        (structure,) = structures_of(document=document)

        first_value = _cell_by_text(structure=structure, text="100")
        second_value = _cell_by_text(structure=structure, text="110")
        assert first_value["column_header_path"] == ["2024", "Q1"]
        assert first_value["row_header_path"] == ["Revenue"]
        assert second_value["column_header_path"] == ["2024", "Q2"]
        assert _cell_by_text(structure=structure, text="Q1")["column_header_path"] == ["2024"]
        assert _cell_by_text(structure=structure, text="2024")["column_header"] is True

    def test_row_section_applies_to_the_rows_below_it(self):
        document = _document()
        cells = [
            _cell(text="Item", rows=(0, 1), cols=(0, 1), column_header=True),
            _cell(text="Operating costs", rows=(4, 5), cols=(0, 1), section=True),
            _cell(text="Rent", rows=(5, 6), cols=(0, 1)),
            _cell(text="Before", rows=(2, 3), cols=(0, 1)),
        ]
        _table(document=document, cells=cells, rows=6, cols=1)

        (structure,) = structures_of(document=document)

        assert _cell_by_text(structure=structure, text="Rent")["section"] == "Operating costs"
        assert _cell_by_text(structure=structure, text="Before")["section"] is None
        assert _cell_by_text(structure=structure, text="Operating costs")["row_section"] is True

    def test_headerless_table_keeps_empty_paths_and_false_flags(self):
        document = _document()
        cells = [
            _cell(text="x", rows=(0, 1), cols=(0, 1)),
            _cell(text="Total costs", rows=(1, 2), cols=(0, 1), section=True),
            _cell(text="y", rows=(2, 3), cols=(0, 1)),
        ]
        _table(document=document, cells=cells, rows=3, cols=1)

        (structure,) = structures_of(document=document)

        for cell in structure["tables"][0]["cells"]:
            assert cell["column_header_path"] == []
            assert cell["row_header_path"] == []
            assert cell["column_header"] is False
            assert cell["row_header"] is False
        assert _cell_by_text(structure=structure, text="y")["section"] == "Total costs"

    def test_recorded_table_lists_each_origin_cell_once_with_header_ancestry(self):
        document = load_document("table.pdf")

        (structure,) = structures_of(document=document)

        cells = structure["tables"][0]["cells"]
        spans = [(c["start_row"], c["end_row"], c["start_col"], c["end_col"], c["text"]) for c in cells]
        assert len(cells) == len(document.tables[0].data.table_cells)
        assert len(spans) == len(set(spans))
        first_quarter = next(c for c in cells if c["text"] == "Q1" and c["start_col"] == 1)
        assert first_quarter["column_header_path"] == ["2024"]

    def test_recorded_pptx_merged_header_table_lists_origin_cells_once(self):
        document = load_document("sales.pptx")

        (structure,) = structures_of(document=document)

        cells = structure["tables"][0]["cells"]
        assert len(cells) == len(document.tables[0].data.table_cells)
        assert any(cell["end_col"] - cell["start_col"] > 1 for cell in cells)


@pytest.mark.unit
class TestTableWorkGrowsLinearly:
    @staticmethod
    def _grid(*, cells: int, row_headers: bool = False) -> DoclingDocument:
        document = _document()
        rows = cells // 10
        grid = [
            _cell(text=f"{r}-{c}", rows=(r, r + 1), cols=(c, c + 1), row_header=row_headers and c == 0)
            for r in range(rows)
            for c in range(10)
        ]
        _table(document=document, cells=grid, rows=rows, cols=10)
        return document

    @staticmethod
    def _seconds(*, document: DoclingDocument) -> float:
        cells = document.tables[0].data.table_cells
        best = float("inf")
        for _ in range(5):
            started = time.perf_counter()
            ChunkStructure._cells(cells=cells)
            best = min(best, time.perf_counter() - started)
        return best

    def test_headerless_table_four_times_larger_takes_under_five_times_as_long(self):
        small, large = self._grid(cells=1000), self._grid(cells=4000)

        assert self._seconds(document=large) < 5 * self._seconds(document=small)

    def test_row_header_table_four_times_larger_takes_under_six_times_as_long(self):
        small, large = self._grid(cells=1000, row_headers=True), self._grid(cells=4000, row_headers=True)

        assert self._seconds(document=large) < 6 * self._seconds(document=small)

    def test_headers_and_sections_still_resolve_in_a_large_table(self):
        document = _document()
        cells = [_cell(text="Region", rows=(0, 1), cols=(0, 1), column_header=True, row_header=False)]
        for row in range(1, 301):
            cells.append(_cell(text=f"section {row}", rows=(row, row + 1), cols=(0, 1), section=True))
            cells.append(_cell(text=f"value {row}", rows=(row, row + 1), cols=(1, 2)))
        _table(document=document, cells=cells, rows=301, cols=2)

        structures = structures_of(document=document)

        value = _cell_by_text(structure={"tables": [t for st in structures for t in st["tables"]]}, text="value 300")
        assert value["section"] == "section 300"
        assert value["column_header_path"] == []

    def test_multi_row_spanning_header_is_not_duplicated_for_a_multi_row_cell(self):
        document = _document()
        cells = [
            _cell(text="Group A", rows=(0, 2), cols=(0, 1), row_header=True),
            _cell(text="Span", rows=(0, 2), cols=(1, 2)),
            _cell(text="Other", rows=(2, 3), cols=(1, 2)),
        ]
        _table(document=document, cells=cells, rows=3, cols=2)

        (structure,) = structures_of(document=document)

        assert _cell_by_text(structure=structure, text="Span")["row_header_path"] == ["Group A"]
        assert _cell_by_text(structure=structure, text="Other")["row_header_path"] == []


class TestRegionsListsAndCheckboxes:
    def test_elements_inside_a_key_value_region_carry_its_ref_and_the_region_is_listed_once(self):
        document = _document()
        region = document.add_group(label=GroupLabel.KEY_VALUE_AREA, name="invoice header")
        document.add_text(label=DocItemLabel.TEXT, text="Invoice No.", prov=_prov(page=1), parent=region)
        document.add_text(label=DocItemLabel.TEXT, text="INV-001", prov=_prov(page=1), parent=region)
        document.add_text(label=DocItemLabel.TEXT, text="Outside", prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        by_text = {e["ref"]: e["region_ref"] for e in structure["elements"]}
        assert by_text["#/texts/0"] == region.self_ref
        assert by_text["#/texts/1"] == region.self_ref
        assert by_text["#/texts/2"] is None
        assert structure["regions"] == [{"ref": region.self_ref, "label": "key_value_area", "name": "invoice header"}]

    def test_item_nested_below_the_region_gets_the_nearest_region(self):
        document = _document()
        outer = document.add_group(label=GroupLabel.FORM_AREA)
        inner = document.add_group(label=GroupLabel.KEY_VALUE_AREA, parent=outer)
        document.add_text(label=DocItemLabel.TEXT, text="deep", prov=_prov(page=1), parent=inner)

        (structure,) = structures_of(document=document)

        assert structure["elements"][0]["region_ref"] == inner.self_ref

    def test_element_outside_any_region_adds_no_region(self):
        document = _document()
        document.add_text(label=DocItemLabel.TEXT, text="plain", prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        assert structure["regions"] == []

    def test_nested_numbered_list_with_lead_in(self):
        document = _document()
        document.add_text(label=DocItemLabel.TEXT, text="The tenant shall:", prov=_prov(page=1))
        outer = document.add_group(label=GroupLabel.ORDERED_LIST)
        document.add_list_item("pay rent", enumerated=True, marker="1.", parent=outer, prov=_prov(page=1))
        second = document.add_list_item("keep premises", enumerated=True, marker="2.", parent=outer, prov=_prov(page=1))
        inner = document.add_group(label=GroupLabel.LIST, parent=second)
        document.add_list_item("clean", marker="-", parent=inner, prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        infos = {e["ref"]: e["list_info"] for e in structure["elements"] if e["list_info"]}
        keep, clean = infos[second.self_ref], infos["#/texts/3"]
        assert (keep["depth"], keep["ordinal"], keep["enumerated"], keep["marker"]) == (1, 2, True, "2.")
        assert keep["lead_in_text"] == "The tenant shall:"
        assert keep["lead_in_ref"] == "#/texts/0"
        assert keep["list_ref"] == outer.self_ref
        assert (clean["depth"], clean["ordinal"], clean["list_ref"]) == (2, 1, inner.self_ref)
        assert clean["enumerated"] is False

    def test_list_that_is_the_first_child_has_no_lead_in(self):
        document = _document()
        group = document.add_group(label=GroupLabel.LIST)
        document.add_list_item("only", parent=group, prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        info = structure["elements"][0]["list_info"]
        assert info["lead_in_ref"] is None
        assert info["lead_in_text"] is None

    def test_hidden_text_before_a_list_is_not_its_lead_in(self):
        document = _document()
        document.add_text(
            label=DocItemLabel.TEXT, text="Draft only", prov=_prov(page=1), content_layer=ContentLayer.INVISIBLE
        )
        group = document.add_group(label=GroupLabel.LIST)
        document.add_list_item("pay", parent=group, prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        info = structure["elements"][0]["list_info"]
        assert info["lead_in_ref"] is None
        assert info["lead_in_text"] is None

    def test_title_before_a_list_is_not_its_lead_in(self):
        document = _document()
        document.add_title("Lease", prov=_prov(page=1))
        group = document.add_group(label=GroupLabel.LIST)
        document.add_list_item("pay", parent=group, prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        assert structure["elements"][0]["list_info"]["lead_in_text"] is None

    def test_heading_before_a_list_is_not_its_lead_in(self):
        document = _document()
        heading = document.add_heading("Duties", level=1, prov=_prov(page=1))
        group = document.add_group(label=GroupLabel.LIST, parent=heading)
        document.add_list_item("pay", parent=group, prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        assert structure["elements"][0]["list_info"]["lead_in_text"] is None

    def test_non_list_element_has_no_list_info(self):
        document = _document()
        document.add_text(label=DocItemLabel.TEXT, text="plain", prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        assert structure["elements"][0]["list_info"] is None

    def test_checkbox_states(self):
        document = _document()
        document.add_text(label=DocItemLabel.CHECKBOX_SELECTED, text="Paid", prov=_prov(page=1))
        document.add_text(label=DocItemLabel.CHECKBOX_UNSELECTED, text="Overdue", prov=_prov(page=1))
        document.add_text(label=DocItemLabel.TEXT, text="A paragraph", prov=_prov(page=1))

        (structure,) = structures_of(document=document)

        assert [e["checked"] for e in structure["elements"]] == [True, False, None]

    def test_recorded_invoice_has_regions_and_both_checkbox_states(self):
        (*_, last) = structures_of(document=load_document("invoice.pdf"))
        first, *_ = structures_of(document=load_document("invoice.pdf"))

        assert {e["checked"] for e in last["elements"]} == {True, False}
        assert {region["label"] for region in first["regions"]} == {"key_value_area"}
        assert all(e["region_ref"] for e in first["elements"])

    def test_recorded_docx_nested_list_has_depth_two_items(self):
        (structure,) = structures_of(document=load_document("checklist.docx"))

        depths = sorted({e["list_info"]["depth"] for e in structure["elements"] if e["list_info"]})
        assert depths == [1, 2]
        outer = next(e for e in structure["elements"] if e["list_info"] and e["list_info"]["depth"] == 1)
        assert outer["list_info"]["lead_in_text"] == "The inspector shall:"


@pytest.mark.unit
class TestPageConfidence:
    @staticmethod
    def _confidence(*pages: tuple[int, str]) -> dict:
        return {
            "low_grade": "good",
            "pages": [
                {"page_no": number, "mean_grade": "good", "low_grade": grade, "mean_score": 0.7, "low_score": 0.4}
                for number, grade in pages
            ],
        }

    def test_page_values_are_joined_by_page_number_and_the_worst_grade_wins(self):
        document = _document(pages=3)
        document.add_text(label=DocItemLabel.TEXT, text="across pages", prov=_prov(page=2))
        document.add_text(label=DocItemLabel.TEXT, text="and on", prov=_prov(page=3))

        (structure,) = structures_of(
            document=document, confidence=self._confidence((1, "excellent"), (2, "poor"), (3, "good"))
        )

        assert [(p["page_no"], p["low_grade"], p["mean_score"]) for p in structure["pages"]] == [
            (2, "poor", 0.7),
            (3, "good", 0.7),
        ]
        assert structure["low_grade"] == "poor"

    def test_document_level_confidence_only_leaves_page_values_null(self):
        document = _document()
        document.add_text(label=DocItemLabel.TEXT, text="text", prov=_prov(page=1))

        (structure,) = structures_of(document=document, confidence={"low_grade": "fair", "pages": []})

        assert structure["pages"][0]["low_grade"] is None
        assert structure["pages"][0]["mean_score"] is None
        assert structure["low_grade"] is None

    def test_no_confidence_at_all_leaves_page_values_null(self):
        document = _document()
        document.add_text(label=DocItemLabel.TEXT, text="text", prov=_prov(page=1))

        (structure,) = structures_of(document=document, confidence=None)

        assert structure["low_grade"] is None

    @pytest.mark.parametrize("grade", ["unspecified", None])
    def test_unspecified_and_missing_grades_do_not_rank(self, grade):
        document = _document(pages=2)
        document.add_text(label=DocItemLabel.TEXT, text="one", prov=_prov(page=1))
        document.add_text(label=DocItemLabel.TEXT, text="two", prov=_prov(page=2))
        confidence = self._confidence((1, grade), (2, "good"))

        (structure,) = structures_of(document=document, confidence=confidence)

        assert structure["low_grade"] == "good"


@pytest.mark.unit
class TestSharedStructureToTextRow:
    def test_table_payload_is_on_the_first_chunk_and_later_chunks_hold_the_row_text(self):
        row = chunked_row()
        chunks = row["chunked_content"]
        table_ref = load_document(SOURCE).tables[0].self_ref

        assert len(chunks) > 2
        assert [len(chunk["structure"]["tables"]) for chunk in chunks] == [1] + [0] * (len(chunks) - 1)
        assert all(table_ref in [e["ref"] for e in chunk["structure"]["elements"]] for chunk in chunks)
        assert all(chunk["chunk"] for chunk in chunks[1:])

    def test_refs_resolve_in_content_json_and_the_page_grade_is_readable(self):
        row = chunked_row()
        document = DoclingDocument.model_validate_json(row["content_json"])

        for chunk in row["chunked_content"]:
            for element in chunk["structure"]["elements"]:
                assert RefItem(cref=element["ref"]).resolve(document).self_ref == element["ref"]
            assert chunk["structure"]["low_grade"] == row["docling_confidence"]["pages"][0]["low_grade"]
        assert row["content"].lstrip().startswith("<")
