# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Schema alignment and table combination utilities for PyArrow tables."""

import pyarrow as pa
import pyarrow.compute as pc

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.utils.infrastructure.logging import get_logger


def _has_memmap_chunk_column(*, table: pa.Table) -> bool:
    name = OperatorConstants.Columns.CHUNKED_CONTENT
    if name not in table.column_names:
        return False
    col_type = table.schema.field(name).type
    return pa.types.is_struct(col_type) and col_type.get_field_index(DocpipeConstants.CHUNKS_MEMMAP_FILE) != -1


def _align_empty_chunked_content(*, tables: list[pa.Table]) -> list[pa.Table]:
    """Drop empty inline `chunked_content` columns when combining with memmap batches."""
    if not any(_has_memmap_chunk_column(table=table) for table in tables):
        return tables
    name = OperatorConstants.Columns.CHUNKED_CONTENT
    aligned = []
    for table in tables:
        # Empty/all-failed chunker batches emit the typed inline list because they cannot see sibling memmap spills.
        if table.num_rows == 0 and name in table.column_names and pa.types.is_list(table.schema.field(name).type):
            table = table.drop_columns([name])
        aligned.append(table)
    return aligned


def align_table_schema(table: pa.Table, all_cols: dict) -> pa.Table:
    """
    Ensure schema alignment across tables by adding missing columns with null values.

    Args:
        table: PyArrow table to align
        all_cols: Dictionary mapping column names to their PyArrow types

    Returns:
        Aligned PyArrow table with all columns from all_cols
    """
    logger = get_logger()
    try:
        for col in all_cols:
            if col not in table.column_names:
                values = pa.array(pa.nulls(table.num_rows), type=all_cols[col])
                table = table.append_column(col, values)
        # Keep consistent column order
        table = table.select(sorted(all_cols))
    except Exception as e:
        logger.warning("[WARN] Failed to align schema: %s", e)
    return table


def _combine_tables(tables: list[pa.Table], table_type: str) -> pa.Table | None:
    """
    Combine multiple PyArrow tables safely with duplicate ID detection.

    Args:
        tables: List of PyArrow tables to combine
        table_type: Description of table type for logging

    Returns:
        Combined PyArrow table or None if combination fails
    """
    logger = get_logger()
    if not tables:
        return None

    # Filter out None values from the list
    valid_tables = [t for t in tables if t is not None]
    if not valid_tables:
        return None

    try:
        valid_tables = _align_empty_chunked_content(tables=valid_tables)
        combined = pa.concat_tables(valid_tables, promote_options="default")
        # Warn if duplicate IDs
        if OperatorConstants.Columns.ID in combined.column_names:
            unique_ids = pc.count_distinct(combined[OperatorConstants.Columns.ID]).as_py()  # type: ignore[attr-defined]
            total_rows = combined.num_rows
            if unique_ids < total_rows:
                logger.warning("%s contains %s duplicate IDs.", table_type, total_rows - unique_ids)
        return combined
    except Exception as e:
        logger.warning("[WARN] Failed to combine %s: %s", table_type, e)
        return None


def _total_rows(
    tables: pa.Table | dict[str, pa.Table] | list[pa.Table] | None,
) -> int:
    """
    Returns total rows from pa.Table, list, or dict of pa.Table.

    Args:
        tables: Single table, list of tables, dict of tables, or None

    Returns:
        Total number of rows across all tables
    """
    if isinstance(tables, pa.Table):
        return tables.num_rows
    if isinstance(tables, dict):
        return sum(tbl.num_rows for tbl in tables.values())
    if isinstance(tables, list):
        return sum(tbl.num_rows for tbl in tables)
    return 0


__all__ = [
    "_combine_tables",
    "_total_rows",
    "align_table_schema",
]
