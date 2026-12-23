# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Project complete fact roles and citation-ready evidence for a scoped Neo4j read."""

import json
from collections import defaultdict
from collections.abc import Iterator
from typing import Any

from docpipe.core.operators.graph.adapters.neo4j import read_queries as cypher
from docpipe.core.operators.graph.adapters.neo4j.read_identity import ReadIdentity
from docpipe.core.operators.graph.adapters.neo4j.read_session import ProvedChunk, ReadSession, Row
from docpipe.core.operators.graph.domain.chunk_pages import pages_from_structure
from docpipe.core.operators.graph.domain.fact_words import search_words, word_pattern, word_weights
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_EXPANSION_FANOUT,
    EntityId,
    EvidenceEntry,
    FactRole,
    GraphFact,
    GraphId,
)


def _evidence_key(row: Row) -> tuple[int, str, int | None, int | None, tuple[str, ...]]:
    """Match a grounding edge to its original evidence entry."""
    return (
        row.get("sequence", row.get("chunk_sequence")),
        row["quote"],
        row.get("quote_start"),
        row.get("quote_end"),
        tuple(json.loads(row["source_refs_json"])),
    )


def _pages(*, chunk: ProvedChunk, refs: tuple[str, ...]) -> tuple[int, ...] | None:
    """Use page numbers from the chunk's structure.pages list."""
    structure = json.loads(chunk.row.get("structure_json") or "{}")
    return pages_from_structure(structure)


def _ordered_groundings(*, fact: Row, rows: list[Row]) -> list[Row | None]:
    """Keep the writer's evidence indices, including gaps when groundings are absent."""
    remaining: dict[tuple, list[Row]] = defaultdict(list)
    for row in rows:
        remaining[_evidence_key(row)].append(row)
    original = json.loads(fact["evidence_json"])
    order = []
    for item in original:
        matches = remaining[_evidence_key(item)]
        order.append(matches.pop() if matches else None)
    return order


def _indices_intact(*, fact: Row, items: list[EvidenceEntry | None]) -> bool:
    """Keep evidence positions and all sources referenced by value checks."""
    kept = [index for index, evidence in enumerate(items) if evidence is not None]
    if kept != list(range(len(kept))):
        return False
    diagnostics = json.loads(fact["attributes_json"]).get("diagnostics") or {}
    return all(
        check.get("evidence_index") is None or check["evidence_index"] in kept
        for check in diagnostics.get("value_checks") or ()
    )


class ReadFacts:
    """Project facts against the same scoped identity and source proofs for every tool."""

    def __init__(self, *, session: ReadSession, identity: ReadIdentity, graph_id: GraphId) -> None:
        self._session = session
        self._identity = identity
        self._graph_id = graph_id
        self._facts: dict[tuple[str, str, str], GraphFact | None] = {}

    def selected(self, **params: Any) -> Iterator[GraphFact]:
        """Iterate accepted facts for the supplied document, chunk or fact IDs."""
        selectors = {"ids": None, "document": None, "revision": None, "sequence": None} | params
        yield from self._iterate(query=cypher.FACTS, params=selectors)

    def expand(self, *, entity_id: EntityId, relation: str | None = None) -> Iterator[GraphFact]:
        """Bound the facts neighbouring one visible group, counting whole proved facts."""
        members: dict[str, list[str]] = defaultdict(list)
        for document, local_id in self._identity.members(entity_id):
            members[document].append(local_id)
        if not members:
            return
        for count, fact in enumerate(
            self._iterate(query=cypher.EXPANSION, params={"members": dict(members), "relation": relation})
        ):
            if count == MAX_EXPANSION_FANOUT:
                self._session.reasons.append("fanout_limit")
                break
            yield fact

    def matching(self, *, query: str, document_id: str | None, limit: int) -> list[GraphFact]:
        """Return the facts that best match the words of ``query``, best first."""
        words = search_words(text=query)
        if not words:
            return []
        # Neo4j matches a pattern against the whole text; the flags ignore case in every script.
        params = {
            "words": [
                {"text": word, "between_blanks": f" {word} ", "pattern": f"(?isu).*{word_pattern(word=word)}.*"}
                for word in words
            ],
            "document": document_id,
        }
        counts, complete = self._session.rows(query=cypher.WORD_COUNTS, **params)
        if not complete or not counts:
            return []
        weights = word_weights(total=counts[0]["total"], counts=[row["found"] for row in counts])
        # Twice the limit, so a match whose source cannot be proved does not leave a gap.
        rows, _ = self._session.rows(query=cypher.FACTS_WITH_WORDS, weights=weights, matches=2 * limit, **params)
        facts: list[GraphFact] = []
        for row in rows:
            fact = self._project(row)
            if fact is not None:
                facts.append(fact)
            if len(facts) == limit:
                break
        return facts

    def _iterate(self, *, query: str, params: Row) -> Iterator[GraphFact]:
        """Read fact candidates in order so callers can stop after their item cap."""
        after = None
        page_size = 16
        requested = params.get("ids")
        missing = set(requested or ())
        while True:
            rows, complete = self._session.rows(
                query=f"{query} LIMIT $page_size", after=after, page_size=page_size, **params
            )
            for row in rows:
                fact_id = row["fact_id"]
                missing.discard(fact_id)
                key = (row["document_id"], row["revision"], fact_id)
                if key not in self._facts:
                    self._facts[key] = self._project(row)
                if (fact := self._facts[key]) is not None:
                    yield fact
                after = fact_id
            if complete and len(rows) < page_size and missing:
                self._session.reasons.append("unavailable")
            if not complete or len(rows) < page_size or (requested is not None and not missing):
                return

    def _project(self, fact: Row) -> GraphFact | None:
        """Withhold facts whose evidence, roles or anchor cannot be projected."""
        params = {"fact": fact["fact_id"], "document": fact["document_id"], "revision": fact["revision"]}
        evidence = self._evidence(fact=fact, params=params)
        if not evidence:
            return None
        recorded = len(self._session.reasons)
        roles = self._roles(fact=fact, params=params)
        anchor = self._anchor(fact)
        if roles is None or anchor is None:
            # Reads that failed already left a reason. A silent miss means an entity has no visible ID.
            if len(self._session.reasons) == recorded:
                self._session.reasons.append("source_unavailable")
            return None
        return GraphFact(
            graph_id=self._graph_id,
            fact_id=fact["fact_id"],
            document_id=fact["document_id"],
            source_revision=fact["revision"],
            statement=fact["statement"],
            predicate=fact["predicate"],
            roles=roles,
            attributes_json=fact["attributes_json"],
            anchor_kind=fact["anchor_kind"],
            anchor_id=anchor,
            sources=tuple(json.loads(fact["sources_json"])),
            evidence=evidence,
        )

    def _roles(self, *, fact: Row, params: Row) -> tuple[FactRole, ...] | None:
        """Preserve stored role order and require a projected ID for each role."""
        rows, complete = self._session.rows(query=cypher.ROLES, **params)
        if not complete or json.loads(fact.get("unresolved_roles_json") or "[]"):
            return None
        roles = []
        for row in rows:
            entity_id = self._identity.resolve(name_key=row["name_key"], member=(fact["document_id"], row["local_id"]))
            if entity_id is None:
                return None
            roles.append(FactRole(role=row["role"], entity_id=entity_id))
        return tuple(roles)

    def _anchor(self, fact: Row) -> str | None:
        """Map entity anchors through the same groups as roles."""
        if fact["anchor_kind"] == "document":
            return fact["document_id"]
        document, local_id = fact["document_id"], fact["anchor_id"]
        names, complete = self._session.rows(
            query=cypher.ANCHOR, document=document, revision=fact["revision"], local_id=local_id
        )
        if not complete or len(names) != 1:
            return None
        return self._identity.resolve(name_key=names[0], member=(document, local_id))

    def _evidence(self, *, fact: Row, params: Row) -> tuple[EvidenceEntry, ...]:
        """Recover source entries without shifting their original indices."""
        rows, complete = self._session.rows(query=cypher.GROUNDINGS, **params)
        if not complete:
            return ()
        items = [
            self._cite(document=fact["document_id"], row=row) if row else None
            for row in _ordered_groundings(fact=fact, rows=rows)
        ]
        if not items or any(item is None for item in items):
            self._session.reasons.append("source_unavailable")
            if not _indices_intact(fact=fact, items=items):
                return ()
        return tuple(item for item in items if item is not None)

    def _cite(self, *, document: str, row: Row) -> EvidenceEntry | None:
        """Bind this grounding to the authorised attachment text and verify its quote."""
        sequence, quote, start, end, refs = _evidence_key(row)
        chunk = self._session.chunk(document=document, sequence=sequence, revision=row["revision"])
        if chunk is None:
            return None
        normalized = " ".join(quote.split())
        if not normalized or not self._contains_quote(text=chunk.text, quote=normalized, start=start, end=end):
            return None
        return EvidenceEntry(
            document_id=document,
            chunk_sequence_number=sequence,
            quote=quote,
            quote_start=start,
            quote_end=end,
            source_refs=refs,
            pages=_pages(chunk=chunk, refs=refs),
            source_text=chunk.text,
            document_name=chunk.row.get("name"),
            document_location=None,
        )

    @staticmethod
    def _contains_quote(*, text: str, quote: str, start: int | None, end: int | None) -> bool:
        """Use the original span when one is stored and normalize whitespace only."""
        if start is None or end is None:
            return quote in " ".join(text.split())
        return 0 <= start < end <= len(text) and quote == " ".join(text[start:end].split())
