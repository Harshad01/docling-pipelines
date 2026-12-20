# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fact proposals made by code from native Docling structure: table rows, label/value rows and checkboxes.

Code asserts only what the native fields prove. It makes no pair from region membership and no entity from a label.
"""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.operators.extract.kg.application.answer_parsers import (
    SHAPE_CONTINUES,
    SHAPE_HEADED,
    SHAPE_LABEL_VALUE,
)
from docpipe.core.operators.extract.kg.application.document_structure import Checkbox, DocumentStructure, TableInfo
from docpipe.core.operators.extract.kg.application.evidence import build_evidence
from docpipe.core.operators.extract.kg.application.table_shape import TableShapes
from docpipe.core.operators.extract.kg.application.text_matching import collapse_spaces
from docpipe.core.operators.extract.kg.domain.models import (
    SOURCE_STRUCTURE,
    DocumentInput,
    FactClaim,
    Mention,
    SourceProposals,
)
from docpipe.core.operators.graph.domain.models import Evidence, SourceChunk

PREDICATE_ROW = "table row"
PREDICATE_CELL = "table cell"
PREDICATE_CHECKBOX = "checkbox option"
ROW_HEADER_ROLE = "row header"
# A row's quote may carry serializer text between its cells (headers repeated per cell), but not unrelated text.
# shortcut: a fixed ratio between quote length and cell text length, tune with recorded serializers if rows are missed.
_MAX_SPAN_RATIO = 6
_SPAN_SLACK_CHARS = 40


@dataclass
class StructureProposals:
    """What code proposed, the rows it could not place unambiguously, and the warnings it raised."""

    proposals: SourceProposals = field(default_factory=SourceProposals)
    ambiguous_rows: int = 0
    warnings: list[str] = field(default_factory=list)


class _ChunkText:
    """A chunk's text with spaces collapsed, for finding cell texts and mapping hits back to the raw text."""

    def __init__(self, *, chunk: SourceChunk) -> None:
        self.chunk = chunk
        self.collapsed, self.offsets = collapse_spaces(chunk.text)

    def find(self, *, text: str, start: int, stop: int | None = None) -> tuple[int, int] | None:
        """Find the first occurrence of a cell text in `start` to `stop` that is not part of a longer word or number."""
        needle = collapse_spaces(text)[0].strip()
        index = self.collapsed.find(needle, start, stop) if needle else -1
        while index != -1:
            end = index + len(needle)
            if self._stands_alone(needle=needle, start=index, end=end):
                return index, end
            index = self.collapsed.find(needle, index + 1, stop)
        return None

    def raw(self, *, start: int, end: int) -> tuple[int, int]:
        """Map a span of the collapsed text to offsets of the raw chunk text."""
        return self.offsets[start], self.offsets[end - 1] + 1

    def _stands_alone(self, *, needle: str, start: int, end: int) -> bool:
        before = self.collapsed[start - 1] if start else ""
        after = self.collapsed[end] if end < len(self.collapsed) else ""
        if before.isalnum() or after.isalnum():
            return False
        # "1" is not part of "1.5" or "1,500"
        inside_number_after = needle[-1].isdigit() and after in ".," and self.collapsed[end + 1 : end + 2].isdigit()
        inside_number_before = (
            needle[0].isdigit() and before in ".," and self.collapsed[start - 2 : start - 1].isdigit()
        )
        return not (inside_number_after or inside_number_before)


@dataclass(frozen=True)
class _Row:
    """The non-empty origin cells of one table row, in column order."""

    index: int
    cells: tuple[dict[str, Any], ...]


def propose_structure(
    *, document: DocumentInput, structure: DocumentStructure, shapes: TableShapes
) -> StructureProposals:
    """Return the table row, label/value and checkbox proposals of a document."""
    result = StructureProposals()
    texts = {chunk.sequence: _ChunkText(chunk=chunk) for chunk in document.chunks}
    tables = {table.ref: table for table in structure.tables()}
    for table in tables.values():
        verdict = shapes.verdicts.get(table.ref)
        header_table = tables.get(shapes.header_of.get(table.ref, ""))
        if verdict in (SHAPE_HEADED, SHAPE_CONTINUES, SHAPE_LABEL_VALUE):
            _propose_table(
                document=document, table=table, verdict=verdict, header_table=header_table, texts=texts, result=result
            )
    for box in structure.checkboxes():
        _propose_checkbox(document=document, box=box, texts=texts, result=result)
    return result


def _propose_table(
    *,
    document: DocumentInput,
    table: TableInfo,
    verdict: str,
    header_table: TableInfo | None,
    texts: dict[int, _ChunkText],
    result: StructureProposals,
) -> None:
    """Add the row facts of one table, each quoting one span of the chunk that holds its text.

    Identical rows require one span per row. Cell fallback keeps only values that can be assigned to one remaining row.
    """
    label_value = verdict == SHAPE_LABEL_VALUE
    headers = _column_headers(table=header_table or table)
    holders = [texts[sequence] for sequence in table.chunks if sequence in texts]
    rows = _rows(table=table, include_header_rows=label_value)
    unplaced = Counter(_cell_texts(row=row) for row in rows)
    unplaced_cells = Counter(text for row in rows for text in set(_cell_texts(row=row)))
    table_texts = set(unplaced_cells)
    holder_index, cursor = 0, 0
    for row in rows:
        if label_value and len(row.cells) < 2:
            continue  # a label without a value states nothing
        row_texts = _cell_texts(row=row)
        other_texts = table_texts - set(row_texts)
        spans = _place_row(row=row, holders=holders, first=holder_index, cursor=cursor, other_texts=other_texts)
        if not spans:
            cells = row.cells[1:] if label_value else row.cells
            keys = (
                [row.cells[0]["text"].strip()] * len(cells)
                if label_value
                else [_column_key(cell=cell, headers=headers) for cell in cells]
            )
            unique = [
                (key, cell) for key, cell in zip(keys, cells, strict=True) if unplaced_cells[cell["text"].strip()] == 1
            ]
            withheld = _add_cell_facts(
                document=document,
                table=table,
                cells=tuple(cell for _, cell in unique),
                keys=[key for key, _ in unique],
                holders=holders,
                where=(holder_index, cursor),
                other_texts=other_texts,
                result=result,
            )
            result.ambiguous_rows += withheld or len(unique) < len(cells)
            continue
        if len(spans) != unplaced[row_texts]:
            result.ambiguous_rows += 1
            continue
        unplaced[row_texts] -= 1
        unplaced_cells.subtract(set(row_texts))
        holder_index, start, cursor = spans[0]
        keys = [_column_key(cell=cell, headers=headers) for cell in row.cells]
        _add_row_fact(
            document=document,
            table=table,
            row=row,
            keys=keys,
            holder=holders[holder_index],
            span=(start, cursor),
            label_value=label_value,
            result=result,
        )


def _cell_texts(*, row: _Row) -> tuple[str, ...]:
    """Return the stripped texts of a row's cells."""
    return tuple(cell["text"].strip() for cell in row.cells)


def _rows(*, table: TableInfo, include_header_rows: bool) -> list[_Row]:
    """Group a table's non-empty origin cells into rows. Section cells head the rows below them and are no rows."""
    by_row: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for cell in table.cells:
        if cell["text"].strip() and not cell["row_section"] and (include_header_rows or not cell["column_header"]):
            by_row[cell["start_row"]].append(cell)
    return [
        _Row(index=index, cells=tuple(sorted(cells, key=lambda cell: cell["start_col"])))
        for index, cells in sorted(by_row.items())
    ]


def _column_headers(*, table: TableInfo) -> dict[int, list[str]]:
    """Return the header texts above each column of a table, outermost first."""
    headers: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for cell in table.cells:
        if cell["column_header"] and cell["text"].strip():
            for column in range(cell["start_col"], cell["end_col"]):
                headers[column].append((cell["start_row"], cell["text"].strip()))
    return {column: [text for _, text in sorted(entries)] for column, entries in headers.items()}


def _column_key(*, cell: dict[str, Any], headers: dict[int, list[str]]) -> str:
    """Name a cell's value by its column header path, else by its role or position."""
    path = cell["column_header_path"] or headers.get(cell["start_col"], [])
    if path:
        return " > ".join(path)
    return ROW_HEADER_ROLE if cell["row_header"] else f"column {cell['start_col'] + 1}"


def _place_row(
    *, row: _Row, holders: list[_ChunkText], first: int, cursor: int, other_texts: set[str]
) -> list[tuple[int, int, int]]:
    """Find the spans that hold the row's cells in column order, in every chunk from where the previous row ended.

    The search starts where the previous row ended, so repeated identical rows take their own successive spans.
    Returns each candidate as holder index, start and end in collapsed text, empty when no chunk holds the cells in order.
    """
    spans = []
    for index in range(first, len(holders)):
        found = _candidate_spans(
            row=row, holder=holders[index], start=cursor if index == first else 0, other_texts=other_texts
        )
        spans += [(index, start, end) for start, end in found]
    return spans


def _candidate_spans(*, row: _Row, holder: _ChunkText, start: int, other_texts: set[str]) -> list[tuple[int, int]]:
    """Return the tight, separate spans that start at the row's first cell and hold the rest in order.

    Of the spans that end at the same cell the shortest is kept. Spans that overlap an earlier one are dropped.
    """
    start_of_end: dict[int, int] = {}
    hit = holder.find(text=row.cells[0]["text"], start=start)
    while hit is not None:
        end = _follow(row=row, holder=holder, after=hit[1], other_texts=other_texts)
        if end is not None and _is_tight(row=row, length=end - hit[0]):
            start_of_end[end] = max(start_of_end.get(end, hit[0]), hit[0])
        hit = holder.find(text=row.cells[0]["text"], start=hit[0] + 1)
    spans: list[tuple[int, int]] = []
    for end, begin in sorted(start_of_end.items(), key=lambda item: item[1]):
        if not spans or begin >= spans[-1][1]:
            spans.append((begin, end))
    return spans


def _follow(*, row: _Row, holder: _ChunkText, after: int, other_texts: set[str]) -> int | None:
    """Find the remaining cells one after another from `after`. Return where the last one ends.

    The text between two cells must not hold a cell of another row: that would quote through the next row.
    """
    position = after
    for cell in row.cells[1:]:
        hit = holder.find(text=cell["text"], start=position)
        if hit is None or any(holder.find(text=text, start=position, stop=hit[0]) for text in other_texts):
            return None
        position = hit[1]
    return position


def _is_tight(*, row: _Row, length: int) -> bool:
    """Tell whether a span is about as long as its cells, so it does not stretch over unrelated text."""
    return length <= _MAX_SPAN_RATIO * sum(len(cell["text"]) for cell in row.cells) + _SPAN_SLACK_CHARS


def _locator(*, table_ref: str, cell: dict[str, Any]) -> str:
    """Return the JSON locator of a cell origin, parsed by consumers as JSON and never by splitting."""
    return json.dumps(
        {"table_ref": table_ref, "row": cell["start_row"], "col": cell["start_col"]}, separators=(",", ":")
    )


def _add_row_fact(
    *,
    document: DocumentInput,
    table: TableInfo,
    row: _Row,
    keys: list[str],
    holder: _ChunkText,
    span: tuple[int, int],
    label_value: bool,
    result: StructureProposals,
) -> None:
    """Add one fact for a row whose cells share one span of the chunk text.

    The statement holds only the row's cell texts, so every value it asserts is inside the quoted span.
    """
    start, end = holder.raw(start=span[0], end=span[1])
    refs = (table.ref, *(_locator(table_ref=table.ref, cell=cell) for cell in row.cells))
    evidence = Evidence(document.document_id, holder.chunk.sequence, holder.chunk.text[start:end], start, end, refs)
    texts = [cell["text"].strip() for cell in row.cells]
    if label_value:
        statement, predicate = f"{texts[0]}: {', '.join(texts[1:])}", texts[0]
        literals = [(texts[0], value) for value in texts[1:]]
    else:
        statement, predicate = ", ".join(texts), PREDICATE_ROW
        literals = list(zip(keys, texts, strict=True))
    literals += [("section", cell["section"]) for cell in row.cells[:1] if cell.get("section")]
    result.proposals.facts.append(
        FactClaim(
            statement=statement,
            predicate=predicate,
            roles=_row_header_roles(table=table, row=row, document=document, holder=holder, result=result),
            literals=tuple(literals),
            time=None,
            evidence=evidence,
            source=SOURCE_STRUCTURE,
            chunk_sequence_number=holder.chunk.sequence,
        )
    )


def _row_header_roles(
    *, table: TableInfo, row: _Row, document: DocumentInput, holder: _ChunkText, result: StructureProposals
) -> tuple[tuple[str, str], ...]:
    """Propose the cells Docling marks as row headers as names for admission, and role them in the row's fact."""
    roles = []
    for cell in row.cells:
        if not cell["row_header"]:
            continue
        ref = f"structure:{table.ref}:{cell['start_row']}:{cell['start_col']}"
        quote = build_evidence(
            document_id=document.document_id,
            chunk=holder.chunk,
            quote=cell["text"],
            source_refs=[table.ref, _locator(table_ref=table.ref, cell=cell)],
        )
        result.proposals.mentions.append(
            Mention(ref=ref, name=cell["text"].strip(), entity_type=None, evidence=quote, source=SOURCE_STRUCTURE)
        )
        roles.append((ROW_HEADER_ROLE, ref))
    return tuple(roles)


def _add_cell_facts(
    *,
    document: DocumentInput,
    table: TableInfo,
    cells: tuple[dict[str, Any], ...],
    keys: list[str],
    holders: list[_ChunkText],
    where: tuple[int, int],
    other_texts: set[str],
    result: StructureProposals,
) -> bool:
    """Add one fact per cell of a row that has no span. Each cell quotes and asserts only its own text.

    A cell found more than once after `where` (a holder index and an offset), or only behind the text of another row,
    cannot be told apart from that row and is withheld. Returns whether any cell was withheld.
    """
    withheld = False
    for key, cell in zip(keys, cells, strict=True):
        text = cell["text"].strip()
        located = _find_in_holders(holders=holders, where=where, text=text, other_texts=other_texts)
        if located and located.withheld:
            withheld = True
            continue
        holder = holders[located.holder] if located else holders[where[0]]
        refs = (table.ref, _locator(table_ref=table.ref, cell=cell))
        if located:
            start, end = holder.raw(start=located.start, end=located.end)
            evidence = Evidence(
                document.document_id, holder.chunk.sequence, holder.chunk.text[start:end], start, end, refs
            )
        else:
            evidence = Evidence(document.document_id, holder.chunk.sequence, text, None, None, refs)
        result.proposals.facts.append(
            FactClaim(
                statement=text,
                predicate=key,
                roles=(),
                literals=((key, text),),
                time=None,
                evidence=evidence,
                source=SOURCE_STRUCTURE,
                chunk_sequence_number=holder.chunk.sequence,
            )
        )
    return withheld


@dataclass(frozen=True)
class _CellHit:
    """Where a cell text was found in the chunks that hold a table, and whether it cannot be told from another row's."""

    holder: int
    start: int
    end: int
    withheld: bool


def _find_in_holders(
    *, holders: list[_ChunkText], where: tuple[int, int], text: str, other_texts: set[str]
) -> _CellHit | None:
    """Find a cell text from `where` (a holder index and an offset) on, never in the text before it.

    The hit is withheld when the cell occurs again later in any chunk, or when other rows' cell texts stand between
    `where` and the hit.
    """
    first, cursor = where
    for index in range(first, len(holders)):
        hit = holders[index].find(text=text, start=cursor if index == first else 0)
        if hit is None:
            continue
        repeated = holders[index].find(text=text, start=hit[1]) is not None or any(
            later.find(text=text, start=0) for later in holders[index + 1 :]
        )
        behind_other_row = any(
            holders[at].find(text=other, start=cursor if at == first else 0, stop=hit[0] if at == index else None)
            for at in range(first, index + 1)
            for other in other_texts
        )
        return _CellHit(index, hit[0], hit[1], repeated or behind_other_row)
    return None


def _propose_checkbox(
    *, document: DocumentInput, box: Checkbox, texts: dict[int, _ChunkText], result: StructureProposals
) -> None:
    """Add the document-anchored fact of one checkbox: its own option text and state, not linked to any question."""
    if not box.text:
        result.warnings.append(f"checkbox {box.ref} has no option text and states no fact")
        return
    chunk = texts[box.chunk].chunk
    state = "selected" if box.checked else "unselected"
    result.proposals.facts.append(
        FactClaim(
            statement=f"option {box.text}: {state}",
            predicate=PREDICATE_CHECKBOX,
            roles=(),
            literals=(),
            time=None,
            evidence=build_evidence(
                document_id=document.document_id, chunk=chunk, quote=box.text, source_refs=[box.ref]
            ),
            source=SOURCE_STRUCTURE,
            chunk_sequence_number=box.chunk,
        )
    )
