# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Turns the stored cells of a native table into named columns and rows."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import product
from typing import Any

_MAX_GRID = 1_000_000
_TOTAL_LABELS = frozenset({"total", "totals", "subtotal", "sub-total", "grandtotal"})


@dataclass(frozen=True, kw_only=True)
class HeadedTable:
    """A table with a header: unique column names, and one text per column in every row."""

    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


def normalized_name(*, name: str) -> str:
    """Header text without case and white space, so "Networth" and "Net worth" are the same column."""
    return "".join(name.split()).casefold()


def table_id(*, columns: Sequence[str]) -> str:
    """An ID that is the same for the same header names in every document and every call."""
    joined = "\x1f".join(normalized_name(name=name) for name in columns)
    return f"t-{hashlib.sha256(joined.encode()).hexdigest()[:10]}"


def is_total_row(*, row: Sequence[str]) -> bool:
    """Whether the first filled cell is a total label. Labels in other languages are not recognized."""
    first = next((text for text in row if text), "")
    return normalized_name(name=first).rstrip(":") in _TOTAL_LABELS


def headed_table(*, table: Mapping[str, Any]) -> HeadedTable | None:
    """Return the table with its column names, or None when no cell is flagged as a column header.

    A cell that spans rows or columns counts in each of them. Section rows and empty rows are left out.

    Raises:
        ValueError: When a cell is malformed.
    """
    _check_size(table=table)
    taken: set[tuple[int, int]] = set()
    headers: dict[int, list[tuple[int, str]]] = {}
    body: dict[int, dict[int, str]] = {}
    section_rows: set[int] = set()
    width = 0
    for cell in table["cells"]:
        rows, columns, text = _placed(cell=cell)
        if rows.stop > table["num_rows"] or columns.stop > table["num_cols"]:
            raise ValueError("table cell lies outside its table")
        covered = set(product(rows, columns))
        if covered & taken:
            raise ValueError("table cells overlap")
        taken |= covered
        width = max(width, columns.stop)
        if cell.get("column_header"):
            for column in columns:
                headers.setdefault(column, []).append((rows.start, text))
        elif cell.get("row_section"):
            section_rows.update(rows)
        else:
            for row in rows:
                body.setdefault(row, {}).update(dict.fromkeys(columns, text))
    if not headers:
        return None
    filled = (
        tuple(cells.get(column, "") for column in range(width))
        for row, cells in sorted(body.items())
        if row not in section_rows
    )
    return HeadedTable(
        columns=_column_names(headers=headers, width=width), rows=tuple(row for row in filled if any(row))
    )


def _check_size(*, table: Mapping[str, Any]) -> None:
    """Refuse a grid too large to be a real table before its cells are laid out."""
    size = [table["num_rows"], table["num_cols"]]
    if any(type(count) is not int or count < 0 for count in size) or size[0] * size[1] > _MAX_GRID:
        raise ValueError("table has no valid size")


def _placed(*, cell: Any) -> tuple[range, range, str]:
    """The rows and columns a cell covers, and its text on one line."""
    if not isinstance(cell, Mapping) or not isinstance(cell.get("text"), str):
        raise ValueError("table cell has no text")
    offsets = [cell.get(name) for name in ("start_row", "end_row", "start_col", "end_col")]
    valid = [offset for offset in offsets if type(offset) is int and offset >= 0]
    if len(valid) != len(offsets):
        raise ValueError("table cell has no valid position")
    start_row, end_row, start_col, end_col = valid
    if not all(isinstance(cell.get(flag), bool | None) for flag in ("column_header", "row_section")):
        raise ValueError("table cell has no valid role")
    if end_row <= start_row or end_col <= start_col:
        raise ValueError("table cell covers nothing")
    return range(start_row, end_row), range(start_col, end_col), " ".join(cell["text"].split())


def _column_names(*, headers: Mapping[int, list[tuple[int, str]]], width: int) -> tuple[str, ...]:
    """Join stacked headers from top to bottom, name blank ones by position and number repeated ones."""
    names: list[str] = []
    taken: set[str] = set()
    for column in range(width):
        stacked = dict.fromkeys(text for _, text in sorted(headers.get(column, [])) if text)
        base = " / ".join(stacked) or f"column {column + 1}"
        name, copy = base, 1
        while normalized_name(name=name) in taken:
            copy += 1
            name = f"{base} ({copy})"
        taken.add(normalized_name(name=name))
        names.append(name)
    return tuple(names)
