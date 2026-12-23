# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for turning stored table cells into named columns and rows."""

import pytest

from docpipe.core.retrieval.application.table_layout import headed_table, is_total_row, table_id
from tests.unit.core.retrieval.application.table_fakes import cell, grid, stored_table


def test_header_cells_name_the_columns_and_the_other_cells_are_the_rows():
    table = headed_table(table=grid(header=["Item", "Net  worth"], rows=[["Chair", "10"], ["Lamp", "5"]]))

    assert table is not None
    assert table.columns == ("Item", "Net worth")
    assert table.rows == (("Chair", "10"), ("Lamp", "5"))


def test_stacked_headers_are_joined_and_a_spanning_cell_counts_in_each_row_and_column():
    cells = [
        cell("2024", row=0, col=0, cols=2, header=True),
        cell("Q1", row=1, col=0, header=True),
        cell("Q2", row=1, col=1, header=True),
        cell("same", row=2, col=0, rows=2),
        cell("1", row=2, col=1),
        cell("2", row=3, col=1),
        cell("both", row=4, col=0, cols=2),
    ]

    table = headed_table(table=stored_table(*cells))

    assert table is not None
    assert table.columns == ("2024 / Q1", "2024 / Q2")
    assert table.rows == (("same", "1"), ("same", "2"), ("both", "both"))


def test_blank_headers_are_named_by_position_and_repeated_ones_are_numbered():
    table = headed_table(table=grid(header=["", "Price", "price", "PRICE"], rows=[["a", "b", "c", "d"]]))

    assert table is not None
    assert table.columns == ("column 1", "Price", "price (2)", "PRICE (3)")


def test_section_rows_and_empty_rows_are_left_out_and_missing_cells_are_blank():
    cells = [
        cell("Item", row=0, col=0, header=True),
        cell("Price", row=0, col=1, header=True),
        cell("Furniture", row=1, col=0, cols=2, section=True),
        cell("Chair", row=2, col=0),
        cell("", row=3, col=0),
    ]

    table = headed_table(table=stored_table(*cells))

    assert table is not None
    assert table.rows == (("Chair", ""),)


def test_a_table_without_a_header_cell_has_no_layout():
    assert headed_table(table=stored_table(cell("a", row=0, col=0))) is None


@pytest.mark.parametrize(
    "broken",
    [
        {"text": None},
        {"start_row": None},
        {"end_col": "1"},
        {"start_col": -1},
        {"start_row": True},
        {"end_col": 0},
        {"row_section": "false"},
        {"row_section": 1},
        {"column_header": "true"},
    ],
)
def test_a_malformed_cell_is_an_error(broken):
    with pytest.raises(ValueError, match="table cell"):
        headed_table(table={"num_rows": 1, "num_cols": 1, "cells": [cell("a", row=0, col=0) | broken]})


@pytest.mark.parametrize(
    "extra", [cell("99", row=1, col=1), cell("wide", row=1, col=0, cols=2), cell("x", row=9, col=0)]
)
def test_a_cell_over_another_one_or_outside_the_table_is_an_error(extra):
    table = grid(header=["Item", "Price"], rows=[["Chair", "10"]])

    with pytest.raises(ValueError, match="table cell"):
        headed_table(table=table | {"cells": [*table["cells"], extra]})


@pytest.mark.parametrize("size", [{"num_rows": 10**9}, {"num_cols": None}, {"num_rows": -1}])
def test_a_table_without_a_plausible_size_is_an_error(size):
    with pytest.raises(ValueError, match="valid size"):
        headed_table(table=stored_table(cell("a", row=0, col=0)) | size)


def test_the_table_id_ignores_case_and_white_space_but_not_words_or_order():
    assert table_id(columns=["Net worth", "VAT"]) == table_id(columns=["Networth", "vat"])
    assert table_id(columns=["Net worth", "VAT"]) != table_id(columns=["VAT", "Net worth"])
    assert table_id(columns=["Net worth"]) != table_id(columns=["Gross worth"])


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (("Total", "10"), True),
        (("", "Grand total:", "10"), True),
        (("SUBTOTAL", "10"), True),
        (("Total station tripod", "10"), False),
        (("Chair", "Total"), False),
        (("", ""), False),
    ],
)
def test_only_a_row_that_starts_with_a_total_label_is_a_total_row(row, expected):
    assert is_total_row(row=row) is expected
