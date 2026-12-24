# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Small named SQL builders of the file graph reader.

Every query starts from the scope clause, so documents outside the caller's grants are filtered out
before any row is matched, ordered or limited. Only values are bound; table and column names are constants.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from docpipe.core.operators.graph.domain.fact_words import word_pattern
from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.models import DISPOSITION_ACCEPTED
from docpipe.core.operators.graph.domain.read_contract import ReadScope

# Name of the SQL function that applies the writer's name normalization to stored text.
NORMALIZE_FUNCTION = "kg_normalize"


@dataclass(frozen=True)
class Query:
    """SQL text with its bound values."""

    sql: str
    params: tuple[Any, ...] = ()


def scope_clause(*, scope: ReadScope, exact_revision: bool) -> Query:
    """Build the CTE that lists the documents this call may read.

    The scope is already filtered for the caller, so a document is listed when a known-state grant
    names it and the document is completed in the namespace. The graph's own copied `allowed_users`
    is never a gate. With `exact_revision` the grant must also name the stored revision.
    """
    candidates = [
        candidate
        for document_id in scope.grants_by_document()
        for candidate in scope.membership_candidates(document_id=document_id)
    ]
    revision_match = " AND s.revision = d.source_revision" if exact_revision else ""
    sql = (
        "WITH scope AS (SELECT unnest(?::VARCHAR[]) AS document_id, unnest(?::VARCHAR[]) AS revision), "  # nosec B608
        "visible AS (SELECT DISTINCT d.namespace, d.document_id, d.source_revision FROM kg_documents d "
        f"JOIN scope s ON s.document_id = d.document_id{revision_match} "
        "WHERE d.namespace = ? AND d.completed_at IS NOT NULL) "
    )
    params = (
        [candidate.document_id for candidate in candidates],
        [candidate.source_revision for candidate in candidates],
        scope.namespace,
    )
    return Query(sql=sql, params=params)


def with_scope(*, scope_query: Query, body: Query) -> Query:
    """Prefix a query body with the scope clause and bind both parameter groups in order."""
    return Query(sql=scope_query.sql + body.sql, params=(*scope_query.params, *body.params))


def any_visible_document() -> Query:
    """One visible document, enough to prove the namespace is populated for the caller."""
    return Query(sql="SELECT document_id FROM visible ORDER BY document_id")


def documents_by_id(*, document_ids: list[str]) -> Query:
    """Authorized document rows by ID, whatever revision they hold."""
    return Query(
        sql="SELECT d.document_id, d.name, d.source_revision FROM kg_documents d "  # nosec B608
        f"{_visible('d')} WHERE d.document_id IN (SELECT unnest(?::VARCHAR[])) ORDER BY d.document_id",
        params=(document_ids,),
    )


def chunks_by_keys(*, keys: list[tuple[str, int]]) -> Query:
    """Many stored chunks of visible documents."""
    return Query(
        sql="SELECT c.document_id, c.sequence, c.text, c.structure_json FROM kg_chunks c "  # nosec B608
        f"{_visible('c')} JOIN (SELECT unnest(?::VARCHAR[]) AS document_id, unnest(?::BIGINT[]) AS sequence) k "
        "ON c.document_id = k.document_id AND c.sequence = k.sequence ORDER BY c.document_id, c.sequence",
        params=([document_id for document_id, _ in keys], [sequence for _, sequence in keys]),
    )


def local_entities_named(*, name_key: str) -> Query:
    """The visible local entities that share a normalized name."""
    return Query(
        sql="SELECT e.document_id, e.local_id, e.name, e.entity_type FROM kg_local_entities e "  # nosec B608
        f"{_visible('e')} WHERE e.name_key = ? ORDER BY e.document_id, e.local_id",
        params=(name_key,),
    )


def located_mentions_named(*, name_key: str) -> Query:
    """The located mentions of the visible local entities that share a normalized name."""
    return Query(
        sql="SELECT m.document_id, m.local_id, m.chunk_sequence, m.quote, m.quote_start, m.quote_end, "  # nosec B608
        "m.source_refs_json FROM kg_mentions m "
        "JOIN kg_local_entities e ON e.namespace = m.namespace AND e.document_id = m.document_id "
        f"AND e.local_id = m.local_id {_visible('m')} "
        "WHERE e.name_key = ? AND m.quote_start IS NOT NULL AND m.quote_end IS NOT NULL "
        "ORDER BY m.document_id, m.local_id, m.chunk_sequence, m.quote_start",
        params=(name_key,),
    )


def support_named(*, name_key: str) -> Query:
    """The stored support rows of a normalized name that touch at least one visible document."""
    return Query(
        sql="SELECT s.document_a, s.local_a, s.revision_a, s.chunk_a, s.document_b, s.local_b, s.revision_b, "
        "s.chunk_b FROM kg_support s WHERE s.name_key = ? AND EXISTS (SELECT 1 FROM visible v "
        "WHERE v.namespace = s.namespace AND (v.document_id = s.document_a OR v.document_id = s.document_b)) "
        "ORDER BY s.document_a, s.local_a, s.document_b, s.local_b",
        params=(name_key,),
    )


def entity_by_projected_id(*, entity_id: str) -> Query:
    """Names of visible local entities whose own ID hash equals `entity_id`.

    A projected ID is the hash of its smallest member, so that member is found in SQL without scanning
    rows into Python. The hash matches `canonical_entity_id`.
    """
    return Query(
        sql="SELECT DISTINCT e.name_key FROM kg_local_entities e "  # nosec B608
        f"{_visible('e')} WHERE substr(sha256(concat_ws(chr(31), e.namespace, e.name_key, e.document_id, "
        "e.local_id)), 1, 32) = ? ORDER BY e.name_key",
        params=(entity_id,),
    )


def name_keys_matching(*, needle: str) -> Query:
    """Normalized names of visible entities whose name or linked alias contains `needle`."""
    alias_match = (
        "EXISTS (SELECT 1 FROM kg_aliases a WHERE a.namespace = e.namespace AND a.document_id = e.document_id "  # nosec B608
        f"AND a.local_id = e.local_id AND a.status = 'linked' AND {_alias_contains()})"
    )
    return Query(
        sql="SELECT DISTINCT e.name_key FROM kg_local_entities e "  # nosec B608
        f"{_visible('e')} WHERE (contains(e.name_key, ?) OR {alias_match}) ORDER BY e.name_key",
        params=(needle, needle, needle),
    )


def aliases_matching(*, name_key: str, needle: str) -> Query:
    """Linked aliases of the visible entities of one name that contain `needle`."""
    return Query(
        sql="SELECT a.document_id, a.local_id, a.short_name, a.full_name, a.chunk_sequence, a.quote, a.quote_start, "  # nosec B608
        "a.quote_end, a.source_refs_json FROM kg_aliases a "
        "JOIN kg_local_entities e ON e.namespace = a.namespace AND e.document_id = a.document_id "
        f"AND e.local_id = a.local_id {_visible('a')} "
        f"WHERE e.name_key = ? AND a.status = 'linked' AND {_alias_contains()} ORDER BY a.document_id, a.alias_index",
        params=(name_key, needle, needle),
    )


_FACT_COLUMNS = (
    "f.document_id, v.source_revision AS revision, f.fact_id, f.statement, f.predicate, f.attributes_json, f.anchor_kind, f.anchor_id, "
    "f.sources_json, f.evidence_json, f.unresolved_roles_json"
)
_GROUNDED = (
    "EXISTS (SELECT 1 FROM kg_groundings g WHERE g.namespace = f.namespace AND g.document_id = f.document_id "
    "AND g.fact_id = f.fact_id AND g.quote_start IS NOT NULL AND g.quote_end IS NOT NULL)"
)
_USABLE_FACT = f"f.disposition = '{DISPOSITION_ACCEPTED}' AND {_GROUNDED}"


def facts_by_ids(*, fact_ids: list[str]) -> Query:
    """Accepted grounded facts of visible documents with these fact IDs."""
    return Query(
        sql=f"SELECT {_FACT_COLUMNS} FROM kg_facts f {_visible('f')} "  # nosec B608
        f"WHERE f.fact_id IN (SELECT unnest(?::VARCHAR[])) AND {_USABLE_FACT} ORDER BY f.fact_id, f.document_id",
        params=(fact_ids,),
    )


def facts_of_document(*, document_id: str) -> Query:
    """Accepted grounded facts owned by one visible document."""
    return Query(
        sql=f"SELECT {_FACT_COLUMNS} FROM kg_facts f {_visible('f')} "  # nosec B608
        f"WHERE f.document_id = ? AND {_USABLE_FACT} ORDER BY f.fact_id",
        params=(document_id,),
    )


def facts_of_members(*, members: list[LocalKey], relation: str | None) -> Query:
    """Accepted grounded facts that name any member as a role or as their entity anchor."""
    pairs = "SELECT unnest(?::VARCHAR[]) AS document_id, unnest(?::VARCHAR[]) AS local_id"
    predicate = "" if relation is None else " AND f.predicate = ?"
    return Query(
        sql=f"SELECT {_FACT_COLUMNS} FROM kg_facts f {_visible('f')} "  # nosec B608
        f"WHERE {_USABLE_FACT}{predicate} AND ("
        f"EXISTS (SELECT 1 FROM kg_roles r JOIN ({pairs}) m ON m.document_id = r.document_id AND m.local_id = r.local_id "
        "WHERE r.namespace = f.namespace AND r.document_id = f.document_id AND r.fact_id = f.fact_id) "
        f"OR (f.anchor_kind = 'entity' AND (f.document_id, f.anchor_id) IN (SELECT document_id, local_id FROM ({pairs})))"
        ") ORDER BY f.fact_id, f.document_id",
        params=(*([] if relation is None else [relation]), *_pair_lists(members), *_pair_lists(members)),
    )


def word_counts(*, words: Sequence[str], document_id: str | None) -> Query:
    """One row: `total` usable facts of the visible documents, and in `n0`, `n1`, ... how many hold each word."""
    matches = _word_matches(words=words, document_id=document_id)
    counts = "".join(f", count(*) FILTER (WHERE h{i} > 0) AS n{i}" for i in range(len(words)))
    return Query(sql=f"SELECT count(*) AS total{counts} FROM ({matches.sql})", params=matches.params)  # nosec B608


def facts_with_words(*, words: Sequence[str], weights: Sequence[float], document_id: str | None) -> Query:
    """Usable facts of the visible documents that hold any word, best match first."""
    matches = _word_matches(words=words, document_id=document_id)
    score = " + ".join(f"?::DOUBLE * h{i}" for i in range(len(words)))
    return Query(
        sql=f"SELECT {_FACT_COLUMNS} FROM (SELECT *, {score} AS score FROM ({matches.sql})) m "  # nosec B608
        "JOIN kg_facts f ON f.namespace = m.namespace AND f.document_id = m.document_id AND f.fact_id = m.fact_id "
        f"{_visible('f')} WHERE m.score > 0 "
        "ORDER BY m.score DESC, length(f.statement), f.document_id, f.fact_id",
        params=(*weights, *matches.params),
    )


def _word_matches(*, words: Sequence[str], document_id: str | None) -> Query:
    """Per usable fact and word: 1.0 in the predicate or statement, 0.5 only in a located quote, else 0.0."""
    hits = ", ".join(
        f"CASE WHEN regexp_matches(said, ?) THEN 1.0::DOUBLE "
        f"WHEN regexp_matches(quoted, ?) THEN 0.5::DOUBLE ELSE 0.0::DOUBLE END AS h{i}"
        for i in range(len(words))
    )
    one_document = "" if document_id is None else " AND f.document_id = ?"
    return Query(
        sql=f"SELECT namespace, document_id, fact_id, {hits} FROM ("  # nosec B608
        "SELECT f.namespace, f.document_id, f.fact_id, any_value(lower(f.predicate || ' ' || f.statement)) AS said, "
        # A line break ends a word, so two quotes never form one.
        "lower(string_agg(g.quote, chr(10))) AS quoted "
        "FROM kg_facts f JOIN kg_groundings g ON g.namespace = f.namespace AND g.document_id = f.document_id "
        "AND g.fact_id = f.fact_id AND g.quote_start IS NOT NULL AND g.quote_end IS NOT NULL "
        f"{_visible('f')} WHERE f.disposition = '{DISPOSITION_ACCEPTED}'{one_document} "
        "GROUP BY f.namespace, f.document_id, f.fact_id)",
        params=(
            *(pattern for word in words for pattern in [word_pattern(word=word)] * 2),
            *(() if document_id is None else (document_id,)),
        ),
    )


def roles_of_fact(*, document_id: str, fact_id: str) -> Query:
    """Ordered roles of a fact with the normalized name of each role's entity."""
    return Query(
        sql="SELECT r.position, r.role, r.local_id, e.name_key FROM kg_roles r "  # nosec B608
        "JOIN kg_local_entities e ON e.namespace = r.namespace AND e.document_id = r.document_id "
        f"AND e.local_id = r.local_id {_visible('r')} "
        "WHERE r.document_id = ? AND r.fact_id = ? ORDER BY r.position",
        params=(document_id, fact_id),
    )


def groundings_of_fact(*, document_id: str, fact_id: str) -> Query:
    """Located evidence rows of a fact. Their order is not the evidence order, which `evidence_json` holds."""
    return Query(
        sql="SELECT g.chunk_sequence, g.quote, g.quote_start, g.quote_end, g.source_refs_json FROM kg_groundings g "  # nosec B608
        f"{_visible('g')} WHERE g.document_id = ? AND g.fact_id = ? "
        "AND g.quote_start IS NOT NULL AND g.quote_end IS NOT NULL ORDER BY g.rowid",
        params=(document_id, fact_id),
    )


def local_entity_name(*, document_id: str, local_id: str) -> Query:
    """Normalized name of one visible local entity."""
    return Query(
        sql=f"SELECT e.name_key FROM kg_local_entities e {_visible('e')} WHERE e.document_id = ? AND e.local_id = ?",  # nosec B608
        params=(document_id, local_id),
    )


def neighbour_chunks(*, document_id: str, sequence: int, after: bool) -> Query:
    """The stored chunks of one document on one side of `sequence`, nearest first, with the stored revision."""
    comparison, direction = (">", "ASC") if after else ("<", "DESC")
    return Query(
        sql="SELECT c.sequence, d.source_revision FROM kg_chunks c "  # nosec B608
        "JOIN kg_documents d ON d.namespace = c.namespace AND d.document_id = c.document_id "
        f"{_visible('c')} WHERE c.document_id = ? AND c.sequence {comparison} ? "
        f"ORDER BY c.sequence {direction}",
        params=(document_id, sequence),
    )


def facts_in_chunk(*, document_id: str, sequence: int) -> Query:
    """Accepted facts of a visible document that are grounded in one chunk."""
    return Query(
        sql=f"SELECT {_FACT_COLUMNS} FROM kg_facts f {_visible('f')} WHERE f.document_id = ? AND {_USABLE_FACT} "  # nosec B608
        "AND EXISTS (SELECT 1 FROM kg_groundings g WHERE g.namespace = f.namespace AND g.document_id = f.document_id "
        "AND g.fact_id = f.fact_id AND g.chunk_sequence = ? AND g.quote_start IS NOT NULL AND g.quote_end IS NOT NULL) "
        "ORDER BY f.fact_id",
        params=(document_id, sequence),
    )


def mentions_in_chunk(*, document_id: str, sequence: int) -> Query:
    """Located mentions in one chunk, with the normalized name of each mentioned entity."""
    return Query(
        sql="SELECT DISTINCT m.local_id, e.name_key FROM kg_mentions m "  # nosec B608
        "JOIN kg_local_entities e ON e.namespace = m.namespace AND e.document_id = m.document_id "
        f"AND e.local_id = m.local_id {_visible('m')} "
        "WHERE m.document_id = ? AND m.chunk_sequence = ? AND m.quote_start IS NOT NULL AND m.quote_end IS NOT NULL "
        "ORDER BY m.local_id",
        params=(document_id, sequence),
    )


def _pair_lists(members: list[LocalKey]) -> tuple[list[str], list[str]]:
    """Split member pairs into the two parallel lists the SQL unnests."""
    return [document_id for document_id, _ in members], [local_id for _, local_id in members]


def _visible(alias: str) -> str:
    """Join a table to the visible documents of its own namespace."""
    return f"JOIN visible v ON v.namespace = {alias}.namespace AND v.document_id = {alias}.document_id"


def _alias_contains() -> str:
    """SQL condition that matches either alias name against one needle."""
    return f"(contains({NORMALIZE_FUNCTION}(a.short_name), ?) OR contains({NORMALIZE_FUNCTION}(a.full_name), ?))"
