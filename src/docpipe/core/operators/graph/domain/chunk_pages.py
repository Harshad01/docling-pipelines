# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Native page numbers of a stored chunk, read the same way by every graph backend."""

from __future__ import annotations

from typing import Any

MAX_PAGE_NUMBER = 2**31 - 1


def pages_from_structure(structure: Any) -> tuple[int, ...] | None:
    """Return the unique `page_no` values of `structure["pages"]` in source order.

    Only that list is read, never the elements, source refs or chunk position. A page number must be an
    int (not a bool) from 1 to the int32 maximum. Any malformed shape, or no pages at all, gives None.
    """
    if not isinstance(structure, dict):
        return None
    entries = structure.get("pages")
    if not isinstance(entries, list):
        return None
    pages: dict[int, None] = {}
    for entry in entries:
        page_no = entry.get("page_no") if isinstance(entry, dict) else None
        if type(page_no) is not int or not 1 <= page_no <= MAX_PAGE_NUMBER:
            return None
        pages.setdefault(page_no)
    return tuple(pages) or None
