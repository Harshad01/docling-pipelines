# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builds the per-chunk `structure` value from a Docling chunk and the DoclingDocument it was cut from."""

from bisect import bisect_left, bisect_right
from typing import Any

import pyarrow as pa
from docling_core.transforms.chunker.hierarchical_chunker import DocChunk
from docling_core.types.doc import (
    ContentLayer,
    DocItem,
    DocItemLabel,
    DoclingDocument,
    GroupItem,
    GroupLabel,
    ListItem,
    NodeItem,
    RefItem,
    SectionHeaderItem,
    TableItem,
    TextItem,
    TitleItem,
)
from docling_core.types.doc.document import TableCell

_BOX_TYPE = pa.struct(
    [
        pa.field("page_no", pa.int32()),
        pa.field("l", pa.float64()),
        pa.field("t", pa.float64()),
        pa.field("r", pa.float64()),
        pa.field("b", pa.float64()),
        pa.field("coord_origin", pa.string()),
    ]
)

_LIST_INFO_TYPE = pa.struct(
    [
        pa.field("list_ref", pa.string()),
        pa.field("depth", pa.int32()),
        pa.field("ordinal", pa.int32()),
        pa.field("marker", pa.string()),
        pa.field("enumerated", pa.bool_()),
        pa.field("lead_in_ref", pa.string()),
        pa.field("lead_in_text", pa.string()),
    ]
)

_ELEMENT_TYPE = pa.struct(
    [
        pa.field("ref", pa.string()),
        pa.field("label", pa.string()),
        pa.field("provenance", pa.list_(_BOX_TYPE)),
        pa.field("region_ref", pa.string()),
        pa.field("list_info", _LIST_INFO_TYPE),
        pa.field("checked", pa.bool_()),
    ]
)

_REGION_TYPE = pa.struct([pa.field("ref", pa.string()), pa.field("label", pa.string()), pa.field("name", pa.string())])

_CELL_TYPE = pa.struct(
    [
        pa.field("text", pa.string()),
        pa.field("start_row", pa.int32()),
        pa.field("end_row", pa.int32()),
        pa.field("start_col", pa.int32()),
        pa.field("end_col", pa.int32()),
        pa.field("column_header", pa.bool_()),
        pa.field("row_header", pa.bool_()),
        pa.field("row_section", pa.bool_()),
        pa.field("column_header_path", pa.list_(pa.string())),
        pa.field("row_header_path", pa.list_(pa.string())),
        pa.field("section", pa.string()),
    ]
)

_TABLE_TYPE = pa.struct(
    [
        pa.field("ref", pa.string()),
        pa.field("label", pa.string()),
        pa.field("caption", pa.string()),
        pa.field("num_rows", pa.int32()),
        pa.field("num_cols", pa.int32()),
        pa.field("cells", pa.list_(_CELL_TYPE)),
    ]
)

_PAGE_TYPE = pa.struct(
    [
        pa.field("page_no", pa.int32()),
        pa.field("width", pa.float64()),
        pa.field("height", pa.float64()),
        pa.field("mean_grade", pa.string()),
        pa.field("low_grade", pa.string()),
        pa.field("mean_score", pa.float64()),
        pa.field("low_score", pa.float64()),
    ]
)

CHUNK_STRUCTURE_TYPE = pa.struct(
    [
        pa.field("headings", pa.list_(pa.string())),
        pa.field("low_grade", pa.string()),
        pa.field("elements", pa.list_(_ELEMENT_TYPE)),
        pa.field("regions", pa.list_(_REGION_TYPE)),
        pa.field("tables", pa.list_(_TABLE_TYPE)),
        pa.field("pages", pa.list_(_PAGE_TYPE)),
    ]
)

_REGION_LABELS = {GroupLabel.KEY_VALUE_AREA, GroupLabel.FORM_AREA}
_LIST_LABELS = {GroupLabel.LIST, GroupLabel.ORDERED_LIST}
# Docling's grade order, worst first. Other values ("unspecified") do not rank.
_GRADE_ORDER = ("poor", "fair", "good", "excellent")
_PAGE_CONFIDENCE_FIELDS = ("mean_grade", "low_grade", "mean_score", "low_score")


class ChunkStructure:
    """Static builders for the `structure` value of a chunk (see CHUNK_STRUCTURE_TYPE for its shape)."""

    @staticmethod
    def build(
        *,
        chunk: DocChunk,
        document: DoclingDocument,
        confidence: dict[str, Any] | None,
        emitted_table_refs: set[str],
    ) -> dict[str, Any]:
        """Return the structure of one chunk.

        `emitted_table_refs` is shared by all chunks of one document, in reading order, so that
        each table's cells are written on the first chunk that holds the table and nowhere else.
        """
        # The chunk's items are bare DocItems; the typed items (tables, list items) are looked up in the document.
        items = [RefItem(cref=item.self_ref).resolve(document) for item in chunk.meta.doc_items]
        elements = [ChunkStructure._element(item=item, document=document) for item in items]
        pages = ChunkStructure._pages(items=items, document=document, confidence=confidence)
        return {
            "headings": list(chunk.meta.headings or []),
            "low_grade": ChunkStructure._worst_grade(pages=pages),
            "elements": elements,
            "regions": ChunkStructure._regions(items=items, document=document),
            "tables": ChunkStructure._tables(items=items, document=document, emitted_table_refs=emitted_table_refs),
            "pages": pages,
        }

    @staticmethod
    def _element(*, item: DocItem, document: DoclingDocument) -> dict[str, Any]:
        region = ChunkStructure._region_group(item=item, document=document)
        return {
            "ref": item.self_ref,
            "label": item.label.value,
            "provenance": [
                {
                    "page_no": prov.page_no,
                    "l": prov.bbox.l,
                    "t": prov.bbox.t,
                    "r": prov.bbox.r,
                    "b": prov.bbox.b,
                    "coord_origin": prov.bbox.coord_origin.value,
                }
                for prov in item.prov
            ],
            "region_ref": region.self_ref if region else None,
            "list_info": ChunkStructure._list_info(item=item, document=document),
            "checked": ChunkStructure._checked(item=item),
        }

    @staticmethod
    def _checked(*, item: DocItem) -> bool | None:
        if item.label == DocItemLabel.CHECKBOX_SELECTED:
            return True
        if item.label == DocItemLabel.CHECKBOX_UNSELECTED:
            return False
        return None

    @staticmethod
    def _ancestors(*, item: NodeItem, document: DoclingDocument) -> list[NodeItem]:
        """Parents of `item`, nearest first, without the document body."""
        ancestors: list[NodeItem] = []
        parent = item.parent.resolve(document) if item.parent else None
        while parent is not None and parent.self_ref != document.body.self_ref:
            ancestors.append(parent)
            parent = parent.parent.resolve(document) if parent.parent else None
        return ancestors

    @staticmethod
    def _region_group(*, item: DocItem, document: DoclingDocument) -> GroupItem | None:
        for ancestor in ChunkStructure._ancestors(item=item, document=document):
            if isinstance(ancestor, GroupItem) and ancestor.label in _REGION_LABELS:
                return ancestor
        return None

    @staticmethod
    def _regions(*, items: list[DocItem], document: DoclingDocument) -> list[dict[str, Any]]:
        regions: dict[str, dict[str, Any]] = {}
        for item in items:
            group = ChunkStructure._region_group(item=item, document=document)
            if group is not None and group.self_ref not in regions:
                regions[group.self_ref] = {
                    "ref": group.self_ref,
                    "label": group.label.value,
                    "name": group.name or None,
                }
        return list(regions.values())

    @staticmethod
    def _list_info(*, item: DocItem, document: DoclingDocument) -> dict[str, Any] | None:
        if not isinstance(item, ListItem):
            return None
        ancestors = ChunkStructure._ancestors(item=item, document=document)
        list_group = ancestors[0] if ancestors and isinstance(ancestors[0], GroupItem) else None
        if list_group is None or list_group.label not in _LIST_LABELS:
            return None
        depth = sum(1 for ancestor in ancestors if isinstance(ancestor, GroupItem) and ancestor.label in _LIST_LABELS)
        siblings = [child.cref for child in list_group.children]
        list_item_refs = [ref for ref in siblings if ChunkStructure._is_list_item(ref=ref, document=document)]
        lead_in = ChunkStructure._lead_in(list_group=list_group, document=document)
        return {
            "list_ref": list_group.self_ref,
            "depth": depth,
            "ordinal": list_item_refs.index(item.self_ref) + 1,
            "marker": item.marker or None,
            "enumerated": bool(item.enumerated),
            "lead_in_ref": lead_in.self_ref if lead_in else None,
            "lead_in_text": lead_in.text if lead_in else None,
        }

    @staticmethod
    def _is_list_item(*, ref: str, document: DoclingDocument) -> bool:
        return isinstance(RefItem(cref=ref).resolve(document), ListItem)

    @staticmethod
    def _lead_in(*, list_group: GroupItem, document: DoclingDocument) -> TextItem | None:
        """The visible text item right before the list among its parent's children, or None.

        Headings and titles are not lead-ins: they name a section, not the sentence that introduces the list.
        """
        if not list_group.parent:
            return None
        parent = list_group.parent.resolve(document)
        refs = [child.cref for child in parent.children]
        position = refs.index(list_group.self_ref)
        if position == 0:
            return None
        candidate = RefItem(cref=refs[position - 1]).resolve(document)
        if not isinstance(candidate, TextItem) or isinstance(candidate, SectionHeaderItem | TitleItem):
            return None
        return candidate if candidate.content_layer != ContentLayer.INVISIBLE else None

    @staticmethod
    def _tables(
        *, items: list[DocItem], document: DoclingDocument, emitted_table_refs: set[str]
    ) -> list[dict[str, Any]]:
        tables = []
        for item in items:
            if not isinstance(item, TableItem) or item.label != DocItemLabel.TABLE:
                continue
            if item.self_ref in emitted_table_refs:
                continue
            emitted_table_refs.add(item.self_ref)
            tables.append(
                {
                    "ref": item.self_ref,
                    "label": item.label.value,
                    "caption": item.caption_text(document) or None,
                    "num_rows": item.data.num_rows,
                    "num_cols": item.data.num_cols,
                    "cells": ChunkStructure._cells(cells=item.data.table_cells),
                }
            )
        return tables

    @staticmethod
    def _cells(*, cells: list[TableCell]) -> list[dict[str, Any]]:
        # Index headers by the columns or rows they span so each cell checks only overlapping candidates.
        column_headers_by_col: dict[int, list[TableCell]] = {}
        row_headers_by_row: dict[int, list[TableCell]] = {}
        section_cells: list[TableCell] = []
        for cell in cells:
            if cell.column_header:
                for col in range(cell.start_col_offset_idx, cell.end_col_offset_idx):
                    column_headers_by_col.setdefault(col, []).append(cell)
            if cell.row_header:
                for row in range(cell.start_row_offset_idx, cell.end_row_offset_idx):
                    row_headers_by_row.setdefault(row, []).append(cell)
            if cell.row_section:
                section_cells.append(cell)
        sections = sorted(section_cells, key=lambda cell: cell.start_row_offset_idx)
        return [
            {
                "text": cell.text,
                "start_row": cell.start_row_offset_idx,
                "end_row": cell.end_row_offset_idx,
                "start_col": cell.start_col_offset_idx,
                "end_col": cell.end_col_offset_idx,
                "column_header": cell.column_header,
                "row_header": cell.row_header,
                "row_section": cell.row_section,
                "column_header_path": ChunkStructure._column_header_path(
                    cell=cell, column_headers_by_col=column_headers_by_col
                ),
                "row_header_path": ChunkStructure._row_header_path(cell=cell, row_headers_by_row=row_headers_by_row),
                "section": ChunkStructure._section(cell=cell, sections=sections),
            }
            for cell in cells
        ]

    @staticmethod
    def _overlapping_headers(*, start: int, end: int, index: dict[int, list[TableCell]]) -> list[TableCell]:
        if end - start == 1:
            return index.get(start, [])
        seen: set[int] = set()
        candidates: list[TableCell] = []
        for position in range(start, end):
            for header in index.get(position, ()):
                header_id = id(header)
                if header_id not in seen:
                    seen.add(header_id)
                    candidates.append(header)
        return candidates

    @staticmethod
    def _column_header_path(*, cell: TableCell, column_headers_by_col: dict[int, list[TableCell]]) -> list[str]:
        """Texts of the column-header cells above `cell` whose columns overlap its columns, top to bottom."""
        candidates = ChunkStructure._overlapping_headers(
            start=cell.start_col_offset_idx, end=cell.end_col_offset_idx, index=column_headers_by_col
        )
        above = [header for header in candidates if header.end_row_offset_idx <= cell.start_row_offset_idx]
        return [header.text for header in sorted(above, key=lambda header: header.start_row_offset_idx)]

    @staticmethod
    def _row_header_path(*, cell: TableCell, row_headers_by_row: dict[int, list[TableCell]]) -> list[str]:
        """Texts of the row-header cells left of `cell` whose rows overlap its rows, left to right."""
        candidates = ChunkStructure._overlapping_headers(
            start=cell.start_row_offset_idx, end=cell.end_row_offset_idx, index=row_headers_by_row
        )
        left = [header for header in candidates if header.end_col_offset_idx <= cell.start_col_offset_idx]
        return [header.text for header in sorted(left, key=lambda header: header.start_col_offset_idx)]

    @staticmethod
    def _section(*, cell: TableCell, sections: list[TableCell]) -> str | None:
        """Text of the nearest row-section cell starting at or above the cell's first row.

        `sections` is sorted by start row; the first of several on the same row wins.
        """
        index = bisect_right(sections, cell.start_row_offset_idx, key=lambda section: section.start_row_offset_idx)
        if index == 0:
            return None
        nearest_row = sections[index - 1].start_row_offset_idx
        first = bisect_left(sections, nearest_row, key=lambda section: section.start_row_offset_idx)
        return sections[first].text

    @staticmethod
    def _pages(
        *, items: list[DocItem], document: DoclingDocument, confidence: dict[str, Any] | None
    ) -> list[dict[str, Any]]:
        page_numbers = sorted({prov.page_no for item in items for prov in item.prov})
        by_page = {page["page_no"]: page for page in (confidence or {}).get("pages") or []}
        pages = []
        for page_no in page_numbers:
            size = document.pages[page_no].size if page_no in document.pages else None
            scores = by_page.get(page_no, {})
            pages.append(
                {
                    "page_no": page_no,
                    "width": size.width if size else None,
                    "height": size.height if size else None,
                    **{field: scores.get(field) for field in _PAGE_CONFIDENCE_FIELDS},
                }
            )
        return pages

    @staticmethod
    def _worst_grade(*, pages: list[dict[str, Any]]) -> str | None:
        ranked = [page["low_grade"] for page in pages if page["low_grade"] in _GRADE_ORDER]
        return min(ranked, key=_GRADE_ORDER.index, default=None)
