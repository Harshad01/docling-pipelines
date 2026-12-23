# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Assembles citation-ready facts from stored fact rows."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass

from docpipe.core.operators.graph.adapters.file.identity_reader import IdentityReader
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, Row
from docpipe.core.operators.graph.adapters.file.read_sql import groundings_of_fact, local_entity_name, roles_of_fact
from docpipe.core.operators.graph.adapters.file.source_reader import SourceReader
from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.read_contract import EntityId, EvidenceEntry, FactRole, GraphFact, GraphId
from docpipe.core.operators.graph.domain.visible_identity import combine_projections, resolve_required_entity_ids

EvidenceKey = tuple[int, str, int | None, int | None, tuple[str, ...]]


@dataclass(frozen=True, kw_only=True)
class RoleLink:
    """One role of a fact with the projected ID and normalized name of the entity that fills it."""

    role: str
    entity_id: EntityId
    normalized_name: str


@dataclass(frozen=True, kw_only=True)
class FactLinks:
    """The projected entities a fact names: its roles in order, then its entity anchor if it has one."""

    roles: tuple[RoleLink, ...]
    anchor_id: str


class FactReader:
    """Turns stored fact rows into facts the caller may cite.

    A fact is withheld, never partly returned, when a role is unresolved, when a role or entity anchor has
    no projected ID, or when the chunk evidence cannot be proved without shifting the order of the evidence
    entries. A withheld fact makes the call incomplete. Each fact is read once per call, so later uses cost
    no further rows.
    """

    def __init__(
        self, *, session: ReadSession, sources: SourceReader, identity: IdentityReader, graph_id: GraphId
    ) -> None:
        self._session = session
        self._sources = sources
        self._identity = identity
        self._graph_id = graph_id
        self._links: dict[tuple[str, str], FactLinks | None] = {}
        self._built: dict[tuple[str, str], GraphFact | None] = {}

    def collect(self, *, rows: list[Row], limit: int, out: list[GraphFact]) -> None:
        """Append usable facts in row order up to `limit`, noting `result_limit` when a further one exists."""
        for row in rows:
            fact = self.build(row=row)
            if fact is None:
                continue
            if len(out) >= limit:
                self._session.note("result_limit")
                return
            out.append(fact)

    def build(self, *, row: Row) -> GraphFact | None:
        """Assemble one fact, or return None when it cannot be cited whole."""
        key = (row["document_id"], row["fact_id"])
        if key not in self._built:
            self._built[key] = self._assemble(row=row)
        return self._built[key]

    def links(self, *, row: Row) -> FactLinks | None:
        """Resolve the projected entities of a fact, or None when any is not visible."""
        key = (row["document_id"], row["fact_id"])
        if key not in self._links:
            self._links[key] = self._resolve_links(row=row)
        return self._links[key]

    def _assemble(self, *, row: Row) -> GraphFact | None:
        """Build the fact from its links and evidence."""
        links = self.links(row=row)
        evidence = None if links is None else self._evidence(row=row)
        if links is None or evidence is None:
            return None
        return GraphFact(
            graph_id=self._graph_id,
            fact_id=row["fact_id"],
            document_id=row["document_id"],
            source_revision=row["revision"],
            statement=row["statement"],
            predicate=row["predicate"],
            roles=tuple(FactRole(role=link.role, entity_id=link.entity_id) for link in links.roles),
            attributes_json=row["attributes_json"],
            anchor_kind=row["anchor_kind"],
            anchor_id=links.anchor_id,
            sources=tuple(json.loads(row["sources_json"])),
            evidence=evidence,
        )

    def _resolve_links(self, *, row: Row) -> FactLinks | None:
        """Project the IDs of every role and entity anchor, or note why the fact is withheld."""
        reasons_before = len(self._session.reasons)
        links = None if json.loads(row["unresolved_roles_json"]) else self._project_links(row=row)
        if links is None and len(self._session.reasons) == reasons_before:
            # A read that failed already left its reason. A silent miss means an entity has no visible ID.
            self._session.note("source_unavailable")
        return links

    def _project_links(self, *, row: Row) -> FactLinks | None:
        """Project the IDs of every role and entity anchor of a fact."""
        roles = self._session.fetch(body=roles_of_fact(document_id=row["document_id"], fact_id=row["fact_id"]))
        required: list[LocalKey] = [(row["document_id"], role["local_id"]) for role in roles]
        name_keys = {role["name_key"] for role in roles}
        if row["anchor_kind"] == "entity":
            anchor = (row["document_id"], row["anchor_id"])
            required.append(anchor)
            name_keys.update(
                found["name_key"]
                for found in self._session.fetch(body=local_entity_name(document_id=anchor[0], local_id=anchor[1]))
            )
        projection = combine_projections(
            self._identity.view(name_key=name_key).projection for name_key in sorted(name_keys)
        )
        entity_ids = resolve_required_entity_ids(projection=projection, entities=required)
        if entity_ids is None:
            return None
        anchor_id = entity_ids[len(roles)] if row["anchor_kind"] == "entity" else row["anchor_id"]
        return FactLinks(
            roles=tuple(
                RoleLink(role=role["role"], entity_id=EntityId(entity_id), normalized_name=role["name_key"])
                for role, entity_id in zip(roles, entity_ids[: len(roles)], strict=True)
            ),
            anchor_id=anchor_id,
        )

    def _evidence(self, *, row: Row) -> tuple[EvidenceEntry, ...] | None:
        """Proved evidence in the fact's extraction order. A failed entry may only trail, so no kept index shifts."""
        stored: dict[EvidenceKey, list[Row]] = defaultdict(list)
        for grounding in self._session.fetch(
            body=groundings_of_fact(document_id=row["document_id"], fact_id=row["fact_id"])
        ):
            stored[self._evidence_key(grounding)].append(grounding)
        entries: list[EvidenceEntry] = []
        failed = False
        for original in json.loads(row["evidence_json"]):
            matches = stored[self._evidence_key(original)]
            proof = None
            if matches:
                proof = self._sources.proven_chunk(document_id=row["document_id"], sequence=original["chunk_sequence"])
            else:
                self._session.note("source_unavailable")  # this entry has no located grounding
            if proof is None:
                failed = True
            elif failed:
                return None
            else:
                grounding = matches.pop()
                entries.append(
                    EvidenceEntry(
                        document_id=row["document_id"],
                        chunk_sequence_number=grounding["chunk_sequence"],
                        quote=grounding["quote"],
                        quote_start=grounding["quote_start"],
                        quote_end=grounding["quote_end"],
                        source_refs=tuple(json.loads(grounding["source_refs_json"])),
                        pages=proof.pages,
                        source_text=proof.source_text,
                        document_name=proof.document.name,
                        document_location=None,
                    )
                )
        return tuple(entries) or None

    @staticmethod
    def _evidence_key(row: Row) -> EvidenceKey:
        """Match a stored grounding to its entry in the fact's `evidence_json`."""
        return (
            row["chunk_sequence"],
            row["quote"],
            row["quote_start"],
            row["quote_end"],
            tuple(json.loads(row["source_refs_json"])),
        )
