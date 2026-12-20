# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Maps document results to the five typed KG columns of the shared payload."""

from collections.abc import Sequence

import pyarrow as pa

from docpipe.core.operators.extract.kg.domain.results import DocumentResult
from docpipe.core.operators.graph.domain.arrow_schema import (
    ALIASES_COLUMN,
    CARD_COLUMN,
    CHUNK_STATUS_COLUMN,
    ENTITIES_COLUMN,
    FACTS_COLUMN,
    KG_COLUMN_TYPES,
)


def with_kg_columns(*, table: pa.Table, results: Sequence[DocumentResult]) -> pa.Table:
    """Return the table with its KG columns replaced by the results, one result per row.

    Every KG column has its declared type, also for an empty batch, so batches concatenate.
    """
    stale = [name for name in KG_COLUMN_TYPES if name in table.column_names]
    table = table.drop_columns(stale)
    columns = {
        ENTITIES_COLUMN: [result.entities for result in results],
        FACTS_COLUMN: [result.facts for result in results],
        ALIASES_COLUMN: [result.aliases for result in results],
        CHUNK_STATUS_COLUMN: [result.chunk_status for result in results],
        CARD_COLUMN: [result.card for result in results],
    }
    for name, values in columns.items():
        table = table.append_column(name, pa.array(values, type=KG_COLUMN_TYPES[name]))
    return table
