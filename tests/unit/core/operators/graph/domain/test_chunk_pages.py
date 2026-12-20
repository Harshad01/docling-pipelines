# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

from typing import Any

import pytest

from docpipe.core.operators.graph.domain.chunk_pages import MAX_PAGE_NUMBER, pages_from_structure


def _pages(*page_numbers: Any) -> dict:
    return {"pages": [{"page_no": number} for number in page_numbers]}


def test_pages_keep_source_order_without_duplicates() -> None:
    assert pages_from_structure(_pages(3, 2, 3, 5)) == (3, 2, 5)


def test_the_largest_int32_page_is_accepted() -> None:
    assert pages_from_structure(_pages(1, MAX_PAGE_NUMBER)) == (1, MAX_PAGE_NUMBER)


def test_pages_are_never_derived_from_elements() -> None:
    structure = {"pages": [], "elements": [{"ref": "#/texts/0", "provenance": [{"page_no": 4}]}]}

    assert pages_from_structure(structure) is None


@pytest.mark.parametrize(
    "structure",
    [
        None,
        [],
        "pages",
        {},
        {"pages": None},
        {"pages": {"page_no": 1}},
        {"pages": []},
        {"pages": [1]},
        {"pages": [{}]},
        {"pages": [{"page": 1}]},
        _pages(0),
        _pages(-1),
        _pages(MAX_PAGE_NUMBER + 1),
        _pages(True),
        _pages(1.0),
        _pages("1"),
        _pages(None),
        {"pages": [{"page_no": 1}, {"page_no": "x"}]},
    ],
)
def test_a_malformed_shape_or_no_pages_gives_none(structure: Any) -> None:
    assert pages_from_structure(structure) is None
