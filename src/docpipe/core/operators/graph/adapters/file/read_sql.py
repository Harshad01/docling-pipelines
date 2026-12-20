# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Small named SQL builders of the file graph reader.

Every query starts from the scope clause, so documents outside the caller's grants are filtered out
before any row is matched, ordered or limited. Only values are bound; table and column names are constants.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from docpipe.core.operators.graph.domain.read_contract import ACL_UNPROTECTED, ReadScope

# Name of the SQL function that applies the writer's name normalization to stored text.
NORMALIZE_FUNCTION = "kg_normalize"

_ACL_CHECK = "list_contains(from_json(CAST(d.allowed_users AS JSON), '[\"VARCHAR\"]'), ?)"


@dataclass(frozen=True)
class Query:
    """SQL text with its bound values."""

    sql: str
    params: tuple[Any, ...] = ()


def scope_clause(*, scope: ReadScope, exact_revision: bool) -> Query:
    """Build the CTE that lists the documents this caller may read.

    A document is listed when some known-state grant names it, the document is completed in the namespace
    and either that grant removes the user check or the caller is in the document's current `allowed_users`
    (null or empty denies). With `exact_revision` the grant must also name the stored revision.
    """
    candidates = [
        candidate
        for document_id in scope.grants_by_document()
        for candidate in scope.membership_candidates(document_id=document_id)
    ]
    revision_match = " AND s.revision = d.source_revision" if exact_revision else ""
    sql = (
        "WITH scope AS (SELECT unnest(?::VARCHAR[]) AS document_id, unnest(?::VARCHAR[]) AS revision, "
        "unnest(?::VARCHAR[]) AS acl_state), "
        "visible AS (SELECT DISTINCT d.document_id FROM kg_documents d "
        f"JOIN scope s ON s.document_id = d.document_id{revision_match} "
        f"WHERE d.namespace = ? AND d.completed_at IS NOT NULL AND (s.acl_state = '{ACL_UNPROTECTED}' OR {_ACL_CHECK})) "
    )
    params = (
        [candidate.document_id for candidate in candidates],
        [candidate.source_revision for candidate in candidates],
        [candidate.acl_state for candidate in candidates],
        scope.namespace,
        scope.caller,
    )
    return Query(sql=sql, params=params)


def with_scope(*, scope_query: Query, body: Query) -> Query:
    """Prefix a query body with the scope clause and bind both parameter groups in order."""
    return Query(sql=scope_query.sql + body.sql, params=(*scope_query.params, *body.params))


def any_visible_document() -> Query:
    """One visible document, enough to prove the namespace is populated for the caller."""
    return Query(sql="SELECT document_id FROM visible ORDER BY document_id")
