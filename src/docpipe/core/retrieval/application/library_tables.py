# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Exact reads over every native table of one library, for one caller and one run."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from typing import Any, Literal

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceReadError, SourceRow
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReasonCode, merge_reasons
from docpipe.core.retrieval.application.caller_access import caller_is_listed
from docpipe.core.retrieval.application.library_population import (
    LibraryDocument,
    LibraryPopulation,
    LibraryPopulationReader,
)
from docpipe.core.retrieval.application.table_layout import (
    HeadedTable,
    headed_table,
    is_total_row,
    normalized_name,
    table_id,
)
from docpipe.core.retrieval.application.table_numbers import Quantity, decimal_mark, read_quantity
from docpipe.core.retrieval.domain.ports.source_table_read import DocumentTables, SourceTableReadPort

type Operation = Literal["sum", "average", "minimum", "maximum"]

# Documents often repeat the sum of their lines in a summary table, so two sums can be the same money.
REPEAT_NOTE = (
    "Other tables can repeat these amounts or hold totals of a whole document. "
    "Never add or compare results of different tables."
)
MAX_LAYOUTS = 50
MAX_PAGE_ROWS = 100
MAX_TIED_ROWS = 10
MAX_UNITS = 20
_MAX_EXAMPLES = 5
# Adds numbers of up to 28 digits, whole or fractional, exactly; the default of 28 could round the sum.
_PRECISION = 80


@dataclass(frozen=True, kw_only=True)
class TableResult:
    """JSON-ready items, the first one a summary, with the reasons the result is not complete.

    ``documents`` are the ones the items came from.
    """

    items: tuple[dict[str, Any], ...] = ()
    reasons: tuple[ReasonCode, ...] = ()
    notes: tuple[str, ...] = ()
    documents: frozenset[LibraryDocument] = frozenset()


@dataclass(frozen=True, kw_only=True)
class _SourceTable:
    """One headed table, its position in its document, and that document."""

    document_id: str
    document_name: str | None
    revision: str | None
    number: int
    content: HeadedTable


@dataclass(kw_only=True)
class _Scan:
    """What one pass over the library found. ``finished`` is False when no result may be given at all."""

    tables: list[_SourceTable] = field(default_factory=list)
    documents: set[LibraryDocument] = field(default_factory=set)
    without_header: int = 0
    reasons: list[ReasonCode] = field(default_factory=list)
    finished: bool = True


@dataclass(frozen=True, kw_only=True)
class _Row:
    """One row with its document and, when a column was read as numbers, the number."""

    table: _SourceTable
    number: int
    cells: tuple[str, ...]
    quantity: Quantity | None = None

    @property
    def row_id(self) -> str:
        """An ID that names this row until its document changes, in any order and selection of rows."""
        parts = (self.table.document_id, self.table.revision, self.table.number, self.number)
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:12]


@dataclass(frozen=True, kw_only=True)
class LibraryTableSource:
    """The stores behind the table tools. ``max_result_chars`` is the size limit of one tool result."""

    population: LibraryPopulationReader
    reader: SourceTableReadPort
    reserved_principals: frozenset[str]
    max_result_chars: int

    def open_run(self, *, library_id: str, caller: str) -> LibraryTables:
        """Bind the reads of one run to its library and caller."""
        return LibraryTables(source=self, library_id=library_id, caller=caller)


class LibraryTables:
    """The table reads of one run. It remembers which documents the delivered results came from."""

    def __init__(self, *, source: LibraryTableSource, library_id: str, caller: str) -> None:
        self._source = source
        self._library_id = library_id
        self._caller = caller
        self._documents_used: set[LibraryDocument] = set()

    @property
    def has_evidence(self) -> bool:
        """Whether a delivered result came from any document."""
        return bool(self._documents_used)

    def record_delivery(self, *, result: TableResult) -> None:
        """Remember the documents of a result the agent was given. A result that came too late is not recorded."""
        self._documents_used |= result.documents

    def population(self, *, deadline: CallDeadline) -> LibraryPopulation:
        """The documents the caller may read now."""
        return self._source.population.read(library_id=self._library_id, caller=self._caller, deadline=deadline)

    def sources_hold(self, *, deadline: CallDeadline) -> bool:
        """Whether the caller may still read every document used so far, in its set and at the same revision.

        A document added since then is no loss: the answer describes the library when it was read.
        """
        return self.population(deadline=deadline).still_offers(documents=self._documents_used.copy())

    def list_layouts(self, *, deadline: CallDeadline) -> TableResult:
        """One item per layout, the ones with the most rows first."""
        scan = self._scan(deadline=deadline)
        if not scan.finished:
            return TableResult(reasons=merge_reasons(scan.reasons))
        tables_by_id: dict[str, list[_SourceTable]] = {}
        for table in scan.tables:
            tables_by_id.setdefault(table_id(columns=table.content.columns), []).append(table)
        layouts: list[dict[str, Any]] = [
            {
                "table_id": key,
                "columns": list(tables[0].content.columns),
                "tables": len(tables),
                "rows": sum(len(table.content.rows) for table in tables),
                "documents": len({table.document_id for table in tables}),
            }
            for key, tables in tables_by_id.items()
        ]
        layouts.sort(key=lambda layout: (-layout["rows"], layout["table_id"]))
        summary = {"layouts_total": len(layouts), "tables_without_header": scan.without_header}
        too_many: tuple[ReasonCode, ...] = ("result_limit",) if len(layouts) > MAX_LAYOUTS else ()
        return TableResult(
            items=(summary, *layouts[:MAX_LAYOUTS]),
            reasons=merge_reasons(scan.reasons, too_many),
            documents=frozenset(scan.documents),
        )

    def read_rows(
        self,
        *,
        layout_id: str,
        columns: Sequence[str] | None,
        sort_by: str | None,
        descending: bool,
        document_id: str | None,
        offset: int,
        deadline: CallDeadline,
    ) -> TableResult:
        """One page of rows, sized to fit a tool result.

        ``next_offset`` is the last item. The agent loop cuts a result from its end, so a page that lost rows
        never names a next offset that would skip them.
        """
        scan = self._scan(deadline=deadline, layout_id=layout_id, document_id=document_id)
        if refusal := self._refusal(scan=scan):
            return refusal
        names = scan.tables[0].content.columns
        shown = self._positions(names=names, wanted=names if columns is None else columns)
        sort_position = None if sort_by is None else self._position(names=names, wanted=sort_by)
        if shown is None or (sort_by is not None and sort_position is None):
            return self._unknown_column(names=names, scan=scan)
        summary: dict[str, Any] = {"columns": [names[position] for position in shown]}
        if sort_position is None:
            rows = [
                _Row(table=table, number=number, cells=cells)
                for table in scan.tables
                for number, cells in enumerate(table.content.rows)
            ]
        else:
            rows, sorted_as = self._sorted_rows(tables=scan.tables, position=sort_position, descending=descending)
            summary["sorted_as"] = sorted_as
        page = self._page(rows=rows[offset:], shown=shown)
        end = offset + sum(len(item["rows"]) for item in page)
        summary |= {"rows_total": len(rows), "offset": offset}
        following = {"next_offset": end if end < len(rows) else None}
        return TableResult(
            items=(summary, *page, following),
            reasons=merge_reasons(scan.reasons),
            documents=frozenset(scan.documents),
        )

    def calculate(
        self,
        *,
        layout_id: str,
        column: str,
        operation: Operation,
        document_id: str | None,
        deadline: CallDeadline,
        row_ids: Sequence[str] | None = None,
    ) -> TableResult:
        """Calculate over every row, or the chosen ones, separately for each unit. Total rows are left out."""
        scan = self._scan(deadline=deadline, layout_id=layout_id, document_id=document_id)
        if refusal := self._refusal(scan=scan):
            return refusal
        names = scan.tables[0].content.columns
        position = self._position(names=names, wanted=column)
        if position is None:
            return self._unknown_column(names=names, scan=scan)
        rows = list(self._numbered_rows(tables=scan.tables, position=position))
        if row_ids is not None:
            wanted = set(row_ids)
            rows = [row for row in rows if row.row_id in wanted]
            matches = Counter(row.row_id for row in rows)
            # A number over other rows than the chosen ones would look like the answer, so nothing is calculated.
            if unknown := sorted(row_id for row_id in wanted if matches[row_id] != 1):
                return self._unknown_rows(row_ids=unknown, scan=scan)
        counted = [row for row in rows if not is_total_row(row=row.cells)]
        by_unit: dict[str, list[_Row]] = {}
        unreadable: list[str] = []
        for row in counted:
            text = row.cells[position]
            if row.quantity is not None:
                by_unit.setdefault(row.quantity.unit, []).append(row)
            elif any(character.isdigit() for character in text):
                unreadable.append(text)
        used = sum(len(unit_rows) for unit_rows in by_unit.values())
        summary = {
            "operation": operation,
            "column": names[position],
            "rows_used": used,
            "rows_without_number": len(counted) - used - len(unreadable),
            "unreadable_numbers": len(unreadable),
            "unreadable_examples": unreadable[:_MAX_EXAMPLES],
            "total_rows_left_out": len(rows) - len(counted),
        }
        units = sorted(by_unit.items(), key=lambda item: -len(item[1]))
        items = [
            item
            for unit, unit_rows in units[:MAX_UNITS]
            for item in self._unit_result(unit=unit, rows=unit_rows, operation=operation)
        ]
        gaps: tuple[ReasonCode, ...] = ("source_unavailable",) if unreadable else ()
        too_many: tuple[ReasonCode, ...] = ("result_limit",) if len(units) > MAX_UNITS else ()
        return TableResult(
            items=(summary, *items),
            reasons=merge_reasons(scan.reasons, gaps, too_many),
            notes=(REPEAT_NOTE,),
            documents=frozenset(scan.documents),
        )

    def _scan(self, *, deadline: CallDeadline, layout_id: str | None = None, document_id: str | None = None) -> _Scan:
        """Read the headed tables of the whole library, or of one document, optionally of one layout."""
        population = self.population(deadline=deadline)
        scan = _Scan(reasons=list(population.reasons))
        if "candidate_limit" in population.reasons:
            scan.finished = False
        in_scope = [item for item in population.documents if document_id in (None, item.document_id)]
        if population.conflicting_ids and document_id in (None, *population.conflicting_ids):
            scan.reasons.append("source_unavailable")
        by_set: dict[str, list[LibraryDocument]] = {}
        for item in in_scope:
            by_set.setdefault(item.set_id, []).append(item)
        for set_id, documents in by_set.items():
            is_authorized = self.row_authorizer(documents=documents, protected=set_id in population.protected_set_ids)
            entries = self._source.reader.iter_tables(
                set_id=set_id,
                document_ids=[item.document_id for item in documents],
                is_authorized=is_authorized,
                deadline=deadline,
            )
            try:
                for document, entry in zip(documents, entries, strict=True):
                    self._add(scan=scan, document=document, entry=entry, layout_id=layout_id)
            except SourceReadError:
                scan.reasons.append("unavailable")
        if deadline.expired():
            # A number over part of the library would look like the answer, so nothing is returned.
            scan.finished = False
            scan.reasons = ["deadline"]
        return scan

    def _add(self, *, scan: _Scan, document: LibraryDocument, entry: DocumentTables, layout_id: str | None) -> None:
        """Add the tables of one document, or the reason they are missing."""
        try:
            if entry.tables is None:
                raise ValueError("document cannot be read")
            contents = [headed_table(table=table) for table in entry.tables]
        except (KeyError, TypeError, ValueError):
            scan.reasons.append("source_unavailable")
            return
        for number, content in enumerate(contents):
            if content is None:
                scan.without_header += 1
            elif layout_id in (None, table_id(columns=content.columns)):
                scan.documents.add(document)
                scan.tables.append(
                    _SourceTable(
                        document_id=entry.document_id,
                        document_name=entry.document_name,
                        revision=document.revision,
                        number=number,
                        content=content,
                    )
                )

    def row_authorizer(
        self, *, documents: Sequence[LibraryDocument], protected: bool
    ) -> Callable[[str, SourceRow], bool]:
        """Accept a row only at the listed revision and, in a protected set, only when it lists the caller.

        A row without a revision is refused, because a later change of it could not be noticed.
        """
        revisions = {item.document_id: item.revision for item in documents}

        def is_authorized(document_id: str, row: SourceRow) -> bool:
            return (
                row.revision is not None
                and row.revision == revisions[document_id]
                and (
                    not protected
                    or caller_is_listed(
                        caller=self._caller,
                        allowed_users=row.allowed_users,
                        reserved_principals=self._source.reserved_principals,
                    )
                )
            )

        return is_authorized

    @staticmethod
    def _refusal(*, scan: _Scan) -> TableResult | None:
        """The result when there is nothing to read. Hidden and missing names get the same note."""
        if not scan.finished:
            return TableResult(reasons=merge_reasons(scan.reasons))
        return None if scan.tables else TableResult(reasons=merge_reasons(scan.reasons), notes=("table_not_found",))

    @staticmethod
    def _unknown_column(*, names: Sequence[str], scan: _Scan) -> TableResult:
        return TableResult(
            items=({"columns": list(names)},),
            reasons=merge_reasons(scan.reasons),
            notes=("column_not_found",),
            documents=frozenset(scan.documents),
        )

    @staticmethod
    def _unknown_rows(*, row_ids: Sequence[str], scan: _Scan) -> TableResult:
        return TableResult(
            items=({"row_ids_not_found": list(row_ids[:_MAX_EXAMPLES])},),
            reasons=merge_reasons(scan.reasons),
            notes=("row_not_found",),
            documents=frozenset(scan.documents),
        )

    @staticmethod
    def _position(*, names: Sequence[str], wanted: str) -> int | None:
        """The column with this name, ignoring case and white space. Names are unique in a layout."""
        by_name = {normalized_name(name=name): position for position, name in enumerate(names)}
        return by_name.get(normalized_name(name=wanted))

    @staticmethod
    def _positions(*, names: Sequence[str], wanted: Sequence[str]) -> list[int] | None:
        """The positions of the wanted columns, or None when one of them does not exist."""
        positions = [LibraryTables._position(names=names, wanted=name) for name in wanted]
        found = [position for position in positions if position is not None]
        return found if len(found) == len(positions) else None

    @staticmethod
    def _numbered_rows(*, tables: Sequence[_SourceTable], position: int) -> Iterator[_Row]:
        """Every row with the number in one column, read in the number format of its own table."""
        for table in tables:
            mark = decimal_mark(texts=(text for cells in table.content.rows for text in cells))
            for number, cells in enumerate(table.content.rows):
                quantity = read_quantity(text=cells[position], mark=mark)
                yield _Row(table=table, number=number, cells=cells, quantity=quantity)

    @staticmethod
    def _sorted_rows(
        *, tables: Sequence[_SourceTable], position: int, descending: bool
    ) -> tuple[list[_Row], Literal["number", "text"]]:
        """Sort by number when most filled cells are numbers, else by text. Rows without a value come last."""
        rows = list(LibraryTables._numbered_rows(tables=tables, position=position))
        filled = [row for row in rows if row.cells[position]]
        numbered = [row for row in rows if row.quantity is not None]
        if len(numbered) * 2 > len(filled):
            numbered.sort(key=lambda row: row.quantity.value if row.quantity else Decimal(0), reverse=descending)
            return [*numbered, *(row for row in rows if row.quantity is None)], "number"
        filled.sort(key=lambda row: row.cells[position].casefold(), reverse=descending)
        return [*filled, *(row for row in rows if not row.cells[position])], "text"

    def _page(self, *, rows: Sequence[_Row], shown: Sequence[int]) -> list[dict[str, Any]]:
        """Group neighbouring rows of a document and stop before the result would be cut by the agent loop."""
        items: list[dict[str, Any]] = []
        # The rest of the limit is left for the summary and the result envelope.
        remaining = self._source.max_result_chars * 3 // 4
        previous: _SourceTable | None = None
        for count, row in enumerate(rows[:MAX_PAGE_ROWS]):
            values = [row.cells[position] for position in shown]
            starts_item = previous is None or previous.document_id != row.table.document_id
            rows_by_id = {row.row_id: values}
            item = {"document_id": row.table.document_id, "document_name": row.table.document_name, "rows": rows_by_id}
            remaining -= len(json.dumps(item if starts_item else rows_by_id)) + 2
            if remaining < 0 and count:
                break
            if starts_item:
                items.append(item)
            else:
                items[-1]["rows"] |= rows_by_id
            previous = row.table
        return items

    @staticmethod
    def _unit_result(*, unit: str, rows: Sequence[_Row], operation: Operation) -> Iterator[dict[str, Any]]:
        """The value for one unit, followed by the rows that hold it for a minimum or maximum."""
        numbers = [row.quantity.value for row in rows if row.quantity is not None]
        with localcontext(prec=_PRECISION):
            if operation == "minimum":
                value = min(numbers)
            elif operation == "maximum":
                value = max(numbers)
            else:
                value = sum(numbers, Decimal(0))
            if operation == "average":
                # Two decimals more than the numbers have, so an average of small values does not become zero.
                decimals = len(f"{value:f}".partition(".")[2])
                value = round(value / len(numbers), decimals + 2)
        result = {
            "unit": unit,
            "value": f"{value:f}",
            "rows": len(rows),
            "documents": len({row.table.document_id for row in rows}),
        }
        if operation not in ("minimum", "maximum"):
            yield result
            return
        holders = [row for row in rows if row.quantity is not None and row.quantity.value == value]
        yield result | {"tied_rows": len(holders)}
        for row in holders[:MAX_TIED_ROWS]:
            yield {
                "document_id": row.table.document_id,
                "document_name": row.table.document_name,
                "row": dict(zip(row.table.content.columns, row.cells, strict=True)),
            }
