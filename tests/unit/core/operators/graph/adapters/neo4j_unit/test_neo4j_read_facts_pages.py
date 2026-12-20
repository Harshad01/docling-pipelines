# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the Neo4j _pages helper — verifies pages_from_structure parity with the file reader."""

import json

from docpipe.core.operators.graph.adapters.neo4j.read_facts import _pages
from docpipe.core.operators.graph.adapters.neo4j.read_session import ProvedChunk


def _chunk(structure: dict | None = None, refs: tuple[str, ...] = ()) -> tuple[ProvedChunk, tuple[str, ...]]:
    """Build a minimal ProvedChunk with the given structure and return (chunk, refs)."""
    row = {
        "document_id": "doc-a",
        "revision": "content:doc-a",
        "sequence": 0,
        "text": "Some chunk text.",
        "name": "doc-a.pdf",
        "structure_json": json.dumps(structure) if structure is not None else None,
    }
    chunk = ProvedChunk(row=row, bindings=())
    return chunk, refs


def test_pages_come_from_structure_pages_list_in_source_order() -> None:
    chunk, refs = _chunk({"pages": [{"page_no": 3}, {"page_no": 2}, {"page_no": 3}]})

    assert _pages(chunk=chunk, refs=refs) == (3, 2)


def test_pages_are_not_taken_from_element_provenance() -> None:
    # An element-provenance structure with no top-level pages list must give None.
    structure = {"elements": [{"ref": "#/texts/0", "provenance": [{"page_no": 7}]}]}
    chunk, refs = _chunk(structure, refs=("#/texts/0",))

    assert _pages(chunk=chunk, refs=refs) is None


def test_empty_pages_list_gives_none() -> None:
    chunk, refs = _chunk({"pages": []})

    assert _pages(chunk=chunk, refs=refs) is None


def test_missing_structure_json_gives_none() -> None:
    chunk, refs = _chunk(None)

    assert _pages(chunk=chunk, refs=refs) is None


def test_pages_ignore_source_refs() -> None:
    # Refs must not change the result — pages come from structure.pages only.
    chunk, refs = _chunk({"pages": [{"page_no": 5}]}, refs=("#/texts/0", "#/texts/1"))

    assert _pages(chunk=chunk, refs=refs) == (5,)
