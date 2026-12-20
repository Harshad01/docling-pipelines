# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Assembles citation-ready facts from stored fact rows."""

from __future__ import annotations

import json

from docpipe.core.operators.graph.adapters.file.identity_reader import IdentityReader
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, Row
from docpipe.core.operators.graph.adapters.file.read_sql import groundings_of_fact, local_entity_name, roles_of_fact
from docpipe.core.operators.graph.adapters.file.source_reader import SourceReader
from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.read_contract import EvidenceEntry, FactRole, GraphFact, GraphId
from docpipe.core.operators.graph.domain.visible_identity import combine_projections, resolve_required_entity_ids


class FactReader:
    """Turns stored fact rows into facts the caller may cite.

    A fact is withheld, never partly returned, when a role or entity anchor has no projected ID or when
    the chunk evidence cannot be proved without shifting the order of the evidence entries.
    """

    def __init__(
        self, *, session: ReadSession, sources: SourceReader, identity: IdentityReader, graph_id: GraphId
    ) -> None:
        self._session = session
        self._sources = sources
        self._identity = identity
        self._graph_id = graph_id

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
        roles = self._session.fetch(body=roles_of_fact(document_id=row["document_id"], fact_id=row["fact_id"]))
        entity_ids = self._entity_ids(row=row, roles=roles)
        evidence = self._evidence(row=row)
        if entity_ids is None or evidence is None:
            return None
        anchor_id = entity_ids[-1] if row["anchor_kind"] == "entity" else row["anchor_id"]
        return GraphFact(
            graph_id=self._graph_id,
            fact_id=row["fact_id"],
            document_id=row["document_id"],
            statement=row["statement"],
            predicate=row["predicate"],
            roles=tuple(
                FactRole(role=role["role"], entity_id=entity_id)
                for role, entity_id in zip(roles, entity_ids, strict=False)
            ),
            attributes_json=row["attributes_json"],
            anchor_kind=row["anchor_kind"],
            anchor_id=anchor_id,
            sources=tuple(json.loads(row["sources_json"])),
            evidence=evidence,
        )

    def _entity_ids(self, *, row: Row, roles: list[Row]) -> tuple[str, ...] | None:
        """Projected IDs of the roles, then of the entity anchor when there is one."""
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
        return resolve_required_entity_ids(projection=projection, entities=required)

    def _evidence(self, *, row: Row) -> tuple[EvidenceEntry, ...] | None:
        """Proved evidence in stored order. A failed entry may only trail, so no kept index shifts."""
        entries: list[EvidenceEntry] = []
        failed = False
        for grounding in self._session.fetch(
            body=groundings_of_fact(document_id=row["document_id"], fact_id=row["fact_id"])
        ):
            proof = self._sources.proven_chunk(document_id=row["document_id"], sequence=grounding["chunk_sequence"])
            if proof is None:
                failed = True
            elif failed:
                return None
            else:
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
