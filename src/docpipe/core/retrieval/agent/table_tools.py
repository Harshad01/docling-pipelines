# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The table tools of the agent: what the library's tables look like, their rows, and calculations over them."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.agent_tool import AgentTool, ToolOutcome
from docpipe.core.retrieval.application.library_tables import LibraryTables, TableResult

TABLE_TOOL_NAMES = ("list_tables", "read_table_rows", "calculate_table_column")

_STRICT = ConfigDict(extra="forbid", strict=True)


class ListTablesArguments(BaseModel):
    """``list_tables`` takes no arguments."""

    model_config = _STRICT


class ReadTableRowsArguments(BaseModel):
    """Arguments of ``read_table_rows``."""

    model_config = _STRICT

    table_id: str = Field(min_length=1, max_length=64, description="A table_id from list_tables.")
    columns: list[str] | None = Field(
        default=None, min_length=1, max_length=50, description="Only these columns. Fewer columns fit more rows."
    )
    sort_by: str | None = Field(default=None, description="Sort all rows by this column.")
    descending: bool = Field(default=False, description="Largest or last value first.")
    document_id: str | None = Field(default=None, description="Only rows of this document.")
    offset: int = Field(default=0, ge=0, description="Where to start: 0, or next_offset of the previous page.")


class CalculateTableColumnArguments(BaseModel):
    """Arguments of ``calculate_table_column``."""

    model_config = _STRICT

    table_id: str = Field(min_length=1, max_length=64, description="A table_id from list_tables.")
    column: str = Field(min_length=1, description="The column that holds the numbers.")
    operation: Literal["sum", "average", "minimum", "maximum"]
    document_id: str | None = Field(default=None, description="Only rows of this document.")
    row_ids: list[str] | None = Field(
        default=None, min_length=1, max_length=500, description="Only these rows, by their row_id from read_table_rows."
    )


class TableTools:
    """Builds the table tools over the library tables of one run."""

    @staticmethod
    def build(*, tables: LibraryTables) -> list[AgentTool]:
        """Return the three tools."""

        def list_tables(*, arguments: ListTablesArguments, deadline: CallDeadline) -> ToolOutcome:
            """Answer a ``list_tables`` call."""
            return TableTools.deliver(tables=tables, result=tables.list_layouts(deadline=deadline), deadline=deadline)

        def read_table_rows(*, arguments: ReadTableRowsArguments, deadline: CallDeadline) -> ToolOutcome:
            """Answer a ``read_table_rows`` call."""
            result = tables.read_rows(
                layout_id=arguments.table_id,
                columns=arguments.columns,
                sort_by=arguments.sort_by,
                descending=arguments.descending,
                document_id=arguments.document_id,
                offset=arguments.offset,
                deadline=deadline,
            )
            return TableTools.deliver(tables=tables, result=result, deadline=deadline)

        def calculate_table_column(*, arguments: CalculateTableColumnArguments, deadline: CallDeadline) -> ToolOutcome:
            """Answer a ``calculate_table_column`` call."""
            result = tables.calculate(
                layout_id=arguments.table_id,
                column=arguments.column,
                operation=arguments.operation,
                document_id=arguments.document_id,
                row_ids=arguments.row_ids,
                deadline=deadline,
            )
            return TableTools.deliver(tables=tables, result=result, deadline=deadline)

        return [
            AgentTool.typed(
                name="list_tables",
                description="List every table layout in the library's documents with its table_id, columns and row count.",
                arguments=ListTablesArguments,
                handler=list_tables,
            ),
            AgentTool.typed(
                name="read_table_rows",
                description="Read all rows of a table layout across the library, page by page. Use it to list items, "
                "rank them, or see what else is in one document. Each row comes under its row_id.",
                arguments=ReadTableRowsArguments,
                handler=read_table_rows,
            ),
            AgentTool.typed(
                name="calculate_table_column",
                description="Calculate the sum, average, minimum or maximum of a column over all rows, or over the "
                "rows you chose with row_ids. A minimum or maximum comes with the rows that hold it.",
                arguments=CalculateTableColumnArguments,
                handler=calculate_table_column,
            ),
        ]

    @staticmethod
    def deliver(*, tables: LibraryTables, result: TableResult, deadline: CallDeadline) -> ToolOutcome:
        """Hand a result to the agent and record its documents, unless it came too late."""
        if deadline.expired():
            return ToolOutcome(incomplete=True, reasons=("deadline",))
        tables.record_delivery(result=result)
        return ToolOutcome(
            items=result.items, incomplete=bool(result.reasons), reasons=result.reasons, notes=result.notes
        )
