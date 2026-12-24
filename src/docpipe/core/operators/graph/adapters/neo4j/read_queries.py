# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Cypher for scoped graph records. Each statement projects one row per graph record."""


def _scope(document: str) -> str:
    """Apply the caller-prefiltered allowlist at its exact revisions."""
    return f"""{document}.namespace = $ns AND {document}.document_id IN $documents
        AND {document}.completed_at IS NOT NULL
        AND {document}.source_revision IN $revisions[{document}.document_id]"""


def _child(*, child: str, document: str = "d") -> str:
    """Keep traversed child nodes inside the same namespace and owning document."""
    return f"{child}.namespace = $ns AND {child}.document_id = {document}.document_id"


_DOCUMENT = "MATCH (d:KGDocument {namespace: $ns})"
_LOCAL = f"{_DOCUMENT}-[:HAS_LOCAL_ENTITY]->(l:KGLocalEntity)"
_LOCAL_SCOPE = f"{_scope('d')} AND {_child(child='l')}"
_CHUNK_SCOPE = _child(child="c")
_CHUNK_ROW = (
    "c{.sequence, .text, .structure_json, document_id: d.document_id, revision: d.source_revision, name: d.name}"
)
_LOCATED = "m.quote_start IS NOT NULL AND m.quote_end IS NOT NULL"
_EVIDENCE = ".quote, .quote_start, .quote_end, .source_refs_json, sequence: c.sequence, revision: d.source_revision"
_GROUNDING = "(f)-[:GROUNDED_IN]->(c:KGChunk)<-[:HAS_CHUNK]-(d)"

PROBE = f"{_DOCUMENT} WHERE {_scope('d')} RETURN true AS row ORDER BY d.document_id LIMIT 1"
DOCUMENT = f"{_DOCUMENT} WHERE {_scope('d')} AND d.document_id = $document RETURN d.document_id AS row"
DOCUMENT_REVISION = f"{_DOCUMENT} WHERE {_scope('d')} AND d.document_id = $document AND d.source_revision = $revision RETURN true AS row"
# Return the stored revision of a completed document regardless of the caller's grant revision.
DOCUMENT_STORED_REVISION = (
    f"{_DOCUMENT} WHERE d.document_id = $document AND d.completed_at IS NOT NULL RETURN d.source_revision AS row"
)

LOCALS = f"""
    {_LOCAL} WHERE {_LOCAL_SCOPE}
        AND ($name_keys IS NULL OR l.name_key IN $name_keys)
        AND ($needle IS NULL OR l.name_key CONTAINS $needle)
        AND EXISTS {{ MATCH (l)-[m:MENTIONED_IN]->(c:KGChunk)<-[:HAS_CHUNK]-(d)
                      WHERE {_CHUNK_SCOPE} AND {_LOCATED} }}
    RETURN l{{.local_id, .name_key, .name, .entity_type, document_id: d.document_id}} AS row
    ORDER BY l.name_key, d.document_id, l.local_id
"""

MENTIONS = f"""
    {_LOCAL}-[m:MENTIONED_IN]->(c:KGChunk)<-[:HAS_CHUNK]-(d)
    WHERE {_LOCAL_SCOPE} AND {_CHUNK_SCOPE} AND {_LOCATED}
        AND l.name_key = $name_key
    RETURN m{{{_EVIDENCE}, document_id: d.document_id, local_id: l.local_id}} AS row
    ORDER BY d.document_id, l.local_id, c.sequence, m.quote_start, m.quote_end, m.quote
"""

ALIASES = f"""
    {_LOCAL}<-[:ALIAS_OF]-(a:KGAlias)<-[:HAS_ALIAS]-(d)
    MATCH (d)-[:HAS_CHUNK]->(c:KGChunk {{sequence: a.chunk_sequence}})
    WHERE {_LOCAL_SCOPE} AND {_child(child="a")} AND {_CHUNK_SCOPE}
        AND a.status = 'linked' AND a.disposition = 'accepted'
    RETURN a{{.short_name, .full_name, .quote, .quote_start, .quote_end, .source_refs_json,
              sequence: c.sequence, revision: d.source_revision,
              document_id: d.document_id, local_id: l.local_id, name_key: l.name_key}} AS row
    ORDER BY d.document_id, a.alias_index
"""

SUPPORT = f"""
    {_LOCAL}-[s:SAME_NAME_SUPPORT]->(r:KGLocalEntity)<-[:HAS_LOCAL_ENTITY]-(b:KGDocument)
    WHERE {_LOCAL_SCOPE} AND {_scope("b")} AND {_child(child="r", document="b")}
        AND l.name_key = $name_key AND r.name_key = $name_key AND s.name_key = $name_key
        AND s.revision_a = d.source_revision AND s.revision_b = b.source_revision
    RETURN s{{.revision_a, .revision_b, .chunk_a, .chunk_b, document_a: d.document_id,
              local_a: l.local_id, document_b: b.document_id, local_b: r.local_id}} AS row
    ORDER BY d.document_id, l.local_id, b.document_id, r.local_id, s.chunk_a, s.chunk_b
"""

CHUNK = f"""
    {_DOCUMENT}-[:HAS_CHUNK]->(c:KGChunk {{sequence: $sequence}})
    WHERE {_scope("d")} AND d.document_id = $document AND {_CHUNK_SCOPE}
    RETURN {_CHUNK_ROW} AS row
"""

CHUNKS = f"""
    UNWIND range(0, size($wanted) - 1) AS position
    WITH position, $wanted[position] AS wanted
    {_DOCUMENT}-[:HAS_CHUNK]->(c:KGChunk {{sequence: wanted.sequence}})
    WHERE {_scope("d")} AND d.document_id = wanted.document AND {_CHUNK_SCOPE}
    RETURN {_CHUNK_ROW} AS row ORDER BY position
"""


def neighbor(*, forwards: bool) -> str:
    """Follow one stored NEXT edge without crossing the document boundary."""
    edge = "-[:NEXT]->" if forwards else "<-[:NEXT]-"
    return f"""
        {_DOCUMENT}-[:HAS_CHUNK]->(seed:KGChunk {{sequence: $sequence}}){edge}(c:KGChunk)<-[:HAS_CHUNK]-(d)
        WHERE {_scope("d")} AND d.document_id = $document AND {_child(child="seed")} AND {_CHUNK_SCOPE}
        RETURN {_CHUNK_ROW} AS row ORDER BY c.sequence LIMIT 1
    """


CHUNK_ENTITIES = f"""
    {_LOCAL}-[m:MENTIONED_IN]->(c:KGChunk {{sequence: $sequence}})<-[:HAS_CHUNK]-(d)
    WHERE {_LOCAL_SCOPE} AND d.document_id = $document AND d.source_revision = $revision
        AND {_CHUNK_SCOPE} AND {_LOCATED}
    RETURN DISTINCT l{{.local_id, .name_key, document_id: d.document_id}} AS row
    ORDER BY row.local_id
"""

_FACT = f"{_DOCUMENT}-[:HAS_FACT]->(f:KGFact)"
_FACT_SCOPE = f"{_scope('d')} AND {_child(child='f')} AND f.disposition = 'accepted'"
_FACT_ROW = """f{.fact_id, .statement, .predicate, .anchor_kind, .anchor_id, .attributes_json, .sources_json,
                 .unresolved_roles_json, .evidence_json, document_id: d.document_id, revision: d.source_revision}"""

FACTS = f"""
    {_FACT} WHERE {_FACT_SCOPE}
        AND ($ids IS NULL OR f.fact_id IN $ids)
        AND ($document IS NULL OR d.document_id = $document)
        AND ($revision IS NULL OR d.source_revision = $revision)
        AND ($after IS NULL OR f.fact_id > $after)
        AND EXISTS {{ MATCH {_GROUNDING} WHERE {_CHUNK_SCOPE} AND ($sequence IS NULL OR c.sequence = $sequence) }}
    RETURN {_FACT_ROW} AS row ORDER BY f.fact_id
"""


def _holds_word(text: str) -> str:
    """Whether a lower-case text padded with blanks holds ``word`` whole. The pattern is slow, so it decides last."""
    return f"({text} CONTAINS word.text AND ({text} CONTAINS word.between_blanks OR {text} =~ word.pattern))"


# Per usable fact and word: 1.0 in the predicate or statement, 0.5 only in a located quote, else 0.0.
_WORD_MATCHES = f"""
    {_FACT}-[m:GROUNDED_IN]->(c:KGChunk)<-[:HAS_CHUNK]-(d)
    WHERE {_FACT_SCOPE} AND {_CHUNK_SCOPE} AND {_LOCATED}
        AND ($document IS NULL OR d.document_id = $document)
    WITH d, f, ' ' + toLower(f.predicate + ' ' + f.statement) + ' ' AS said,
        collect(' ' + toLower(m.quote) + ' ') AS quotes
    WITH d, f, [word IN $words | CASE
        WHEN {_holds_word("said")} THEN 1.0
        WHEN any(quote IN quotes WHERE {_holds_word("quote")}) THEN 0.5
        ELSE 0.0 END] AS hits
"""

WORD_COUNTS = f"""
    {_WORD_MATCHES}
    UNWIND range(0, size($words) - 1) AS word
    WITH word, count(f) AS total, sum(CASE WHEN hits[word] > 0 THEN 1 ELSE 0 END) AS found
    RETURN {{total: total, found: found}} AS row ORDER BY word
"""

FACTS_WITH_WORDS = f"""
    {_WORD_MATCHES}
    WITH d, f, reduce(score = 0.0, word IN range(0, size($words) - 1) | score + $weights[word] * hits[word]) AS score
    WHERE score > 0
    RETURN {_FACT_ROW} AS row ORDER BY score DESC, size(f.statement), d.document_id, f.fact_id LIMIT $matches
"""

EXPANSION = f"""
    {_FACT}<-[:ROLE]-(l:KGLocalEntity)<-[:HAS_LOCAL_ENTITY]-(d)
    WHERE {_FACT_SCOPE} AND {_child(child="l")}
        AND l.local_id IN $members[d.document_id]
        AND ($relation IS NULL OR f.predicate = $relation)
        AND ($after IS NULL OR f.fact_id > $after)
        AND EXISTS {{ MATCH {_GROUNDING} WHERE {_CHUNK_SCOPE} }}
    RETURN DISTINCT {_FACT_ROW} AS row ORDER BY row.fact_id
"""

ROLES = f"""
    {_FACT}<-[r:ROLE]-(l:KGLocalEntity)<-[:HAS_LOCAL_ENTITY]-(d)
    WHERE {_FACT_SCOPE} AND {_child(child="l")}
        AND f.fact_id = $fact AND d.document_id = $document AND d.source_revision = $revision
        AND EXISTS {{ MATCH {_GROUNDING} WHERE {_CHUNK_SCOPE} }}
    RETURN r{{.role, .position, local_id: l.local_id, name_key: l.name_key}} AS row
    ORDER BY row.position
"""

GROUNDINGS = f"""
    {_FACT}-[m:GROUNDED_IN]->(c:KGChunk)<-[:HAS_CHUNK]-(d)
    WHERE {_FACT_SCOPE} AND {_CHUNK_SCOPE}
        AND f.fact_id = $fact AND d.document_id = $document AND d.source_revision = $revision
    RETURN m{{{_EVIDENCE}}} AS row ORDER BY c.sequence, m.quote_start, m.quote_end, m.quote
"""

ANCHOR = f"""
    {_LOCAL} WHERE {_LOCAL_SCOPE}
        AND d.document_id = $document AND d.source_revision = $revision AND l.local_id = $local_id
    RETURN l.name_key AS row
"""
