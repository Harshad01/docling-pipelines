# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builders and an in-memory library of tables, shared by the table tool tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceReadError, SourceRow
from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.application.library_population import LibraryPopulationReader
from docpipe.core.retrieval.application.library_tables import LibraryTables, LibraryTableSource
from docpipe.core.retrieval.domain.ports.source_table_read import DocumentTables, SourceTableReadPort
from tests.unit.core.retrieval.application.fakes import FakeDocument, FakeSourceStore
from tests.unit.core.retrieval.vector_fakes import CALLER, LOCAL_PRINCIPAL, FakeResolver, derivative


def cell(
    text: str, *, row: int, col: int, rows: int = 1, cols: int = 1, header: bool = False, section: bool = False
) -> dict[str, Any]:
    """One stored table cell."""
    return {
        "text": text,
        "start_row": row,
        "end_row": row + rows,
        "start_col": col,
        "end_col": col + cols,
        "column_header": header,
        "row_header": False,
        "row_section": section,
    }


def stored_table(*cells: dict[str, Any]) -> dict[str, Any]:
    """A stored table that is just large enough for its cells."""
    return {
        "num_rows": max(item["end_row"] for item in cells),
        "num_cols": max(item["end_col"] for item in cells),
        "cells": list(cells),
    }


def grid(*, header: Sequence[str], rows: Sequence[Sequence[str]]) -> dict[str, Any]:
    """A stored table with one header row."""
    cells = [cell(text, row=0, col=col, header=True) for col, text in enumerate(header)]
    cells += [cell(text, row=index, col=col) for index, row in enumerate(rows, 1) for col, text in enumerate(row)]
    return stored_table(*cells)


@dataclass
class TableDocument(FakeDocument):
    """A stored document with its tables; None means its structure is missing."""

    tables: tuple[dict[str, Any], ...] | None = ()


class FakeTableStore(FakeSourceStore, SourceTableReadPort):
    """Lists documents like the attachment store and yields their tables behind the access check."""

    def __init__(self) -> None:
        super().__init__()
        self.failing_sets: set[str] = set()
        self.before_tables: Callable[[], None] | None = None

    def put(
        self,
        document_id: str,
        *tables: dict[str, Any],
        set_id: str = "set-1",
        revision: str | None = "h1",
        users: tuple[str, ...] | None = None,
        structured: bool = True,
    ) -> None:
        self.add(
            set_id=set_id,
            document_id=document_id,
            document=TableDocument(
                doc_hash=revision,
                users=users,
                document_name=f"{document_id}.pdf",
                tables=tables if structured else None,
            ),
        )

    def iter_tables(
        self,
        *,
        set_id: str,
        document_ids: Sequence[str],
        is_authorized: Callable[[str, SourceRow], bool],
        deadline: CallDeadline,
    ) -> Iterator[DocumentTables]:
        if self.before_tables is not None:
            self.before_tables()
        if set_id in self.failing_sets:
            raise SourceReadError("set cannot be read")
        for document_id in document_ids:
            document = self.sets[set_id].get(document_id)
            if not isinstance(document, TableDocument):
                yield DocumentTables(document_id=document_id)
                continue
            revision = f"content:{document.doc_hash}" if document.doc_hash else None
            row = SourceRow(revision=revision, allowed_users=document.users)
            allowed = is_authorized(document_id, row)
            yield DocumentTables(
                document_id=document_id,
                document_name=document.document_name if allowed else None,
                tables=document.tables if allowed else None,
            )


def table_source(*, store: FakeTableStore, resolver: FakeResolver, max_result_chars: int = 8_000) -> LibraryTableSource:
    reserved = frozenset({LOCAL_PRINCIPAL})
    return LibraryTableSource(
        population=LibraryPopulationReader(resolver=resolver, membership=store, reserved_principals=reserved),
        reader=store,
        reserved_principals=reserved,
        max_result_chars=max_result_chars,
    )


def library(
    *, store: FakeTableStore, resolver: FakeResolver | None = None, caller: str = CALLER, max_result_chars: int = 8_000
) -> LibraryTables:
    """The tables of one run; by default over the open set ``set-1``."""
    source = table_source(
        store=store, resolver=resolver or FakeResolver(derivative()), max_result_chars=max_result_chars
    )
    return source.open_run(library_id="lib-1", caller=caller)
