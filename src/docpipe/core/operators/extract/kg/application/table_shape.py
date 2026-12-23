# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The table-shape check: short calls over fixed-size batches of a document's tables."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import batched

from docpipe.core.operators.extract.kg.application.answer_json import ResponseError
from docpipe.core.operators.extract.kg.application.answer_parsers import ShapeVerdict, parse_table_shapes
from docpipe.core.operators.extract.kg.application.answer_schemas import (
    SHAPE_CONTINUES,
    SHAPE_HEADED,
    SHAPE_UNCERTAIN,
    TABLE_SHAPE_FORMAT,
)
from docpipe.core.operators.extract.kg.application.document_structure import TableInfo
from docpipe.core.operators.extract.kg.application.model_calls import AskModel
from docpipe.core.operators.extract.kg.application.prompts import (
    SHAPE_BATCH_SIZE,
    SHAPE_PREVIEW_COLUMNS,
    SHAPE_PREVIEW_ROWS,
    TablePreview,
    load_prompt,
    render_shape_message,
)


@dataclass
class TableShapes:
    """The verdict of every table of a document. `header_of` maps a continuing table to the headed table it carries on."""

    verdicts: dict[str, str] = field(default_factory=dict)
    header_of: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    calls: int = 0


def classify_tables(*, tables: Sequence[TableInfo], ask: AskModel) -> TableShapes:
    """Classify the tables of one document, one call per `SHAPE_BATCH_SIZE` tables, in document order.

    A table whose verdict is missing, malformed or unusable is `uncertain` with a warning; no other call is made for it.
    A provider error on one batch leaves only that batch's tables uncertain.

    Args:
        tables: The distinct tables of the document in document order.
        ask: Sends a system and user message with the wanted answer format and returns the answer text.
    """
    shapes = TableShapes()
    system = load_prompt(name="table_shape")
    for batch in batched(tables, SHAPE_BATCH_SIZE):
        ids = {f"t{number}": table for number, table in enumerate(batch, start=1)}
        previews = [_preview(table_id=table_id, table=table) for table_id, table in ids.items()]
        shapes.calls += 1
        try:
            answer = ask(system=system, user=render_shape_message(tables=previews), answer_format=TABLE_SHAPE_FORMAT)
            verdicts, problems = parse_table_shapes(text=answer, table_ids=list(ids))
        except Exception as error:  # any failed call only makes its own tables uncertain
            shapes.warnings.append(f"table shape check failed for {len(ids)} tables: {_reason(error=error)}")
            shapes.verdicts.update(dict.fromkeys((table.ref for table in ids.values()), SHAPE_UNCERTAIN))
            continue
        shapes.warnings.extend(f"table shape: {problem}" for problem in problems)
        _apply_verdicts(shapes=shapes, ids=ids, verdicts=verdicts)
    return shapes


def _apply_verdicts(*, shapes: TableShapes, ids: dict[str, TableInfo], verdicts: dict[str, ShapeVerdict]) -> None:
    """Record the verdicts of one batch. A continuation is valid only when it names an earlier headed table of the batch."""
    position = {table_id: index for index, table_id in enumerate(ids)}
    for table_id, table in ids.items():
        verdict = verdicts.get(table_id)
        if verdict is None:
            shapes.verdicts[table.ref] = SHAPE_UNCERTAIN
        elif verdict.shape != SHAPE_CONTINUES:
            shapes.verdicts[table.ref] = verdict.shape
        elif (
            verdict.target in position
            and position[verdict.target] < position[table_id]
            and verdicts.get(verdict.target, ShapeVerdict(SHAPE_UNCERTAIN)).shape == SHAPE_HEADED
        ):
            shapes.verdicts[table.ref] = SHAPE_CONTINUES
            shapes.header_of[table.ref] = ids[verdict.target].ref
        else:
            shapes.verdicts[table.ref] = SHAPE_UNCERTAIN
            shapes.warnings.append(f"table shape: table {table_id} continues a table that is not an earlier headed one")


def _preview(*, table_id: str, table: TableInfo) -> TablePreview:
    """Return the first rows of a table: its origin cells by row and column."""
    rows: dict[int, list[tuple[int, str]]] = {}
    for cell in table.cells:
        if cell["start_row"] < SHAPE_PREVIEW_ROWS:
            rows.setdefault(cell["start_row"], []).append((cell["start_col"], cell["text"]))
    ordered = [[text for _, text in sorted(cells)][:SHAPE_PREVIEW_COLUMNS] for _, cells in sorted(rows.items())]
    return TablePreview(table_id=table_id, total_rows=table.num_rows, rows=ordered)


def _reason(*, error: Exception) -> str:
    """Name a failed shape call without quoting provider text, which may echo the table content."""
    return "malformed answer" if isinstance(error, ResponseError) else type(error).__name__
