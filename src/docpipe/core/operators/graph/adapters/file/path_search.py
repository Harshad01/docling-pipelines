# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""`find_path`: connections of at most two distinct facts inside the caller's visible graph."""

from __future__ import annotations

from dataclasses import dataclass

from docpipe.core.operators.graph.adapters.file.fact_reader import FactLinks, FactReader, RoleLink
from docpipe.core.operators.graph.adapters.file.identity_reader import IdentityReader
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, Row
from docpipe.core.operators.graph.adapters.file.read_sql import facts_of_members
from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_EXPANSION_FANOUT,
    EntityId,
    PathItem,
    PathStep,
)

FactKey = tuple[str, str]


@dataclass(frozen=True, kw_only=True)
class _Hop:
    """A fact crossed from one entity to the next, with the roles it is crossed through."""

    row: Row
    from_role: str
    to_role: str
    to_entity_id: EntityId

    @property
    def key(self) -> FactKey:
        """The fact this hop crosses, as (document ID, fact ID)."""
        return (self.row["document_id"], self.row["fact_id"])


class PathSearch:
    """Searches role connections with every expansion restricted to the visible graph.

    Facts, entities and identity come only from scoped reads, so a path that exists only through hidden
    evidence is never found and never influences which visible path is chosen.
    """

    def __init__(self, *, session: ReadSession, identity: IdentityReader, facts: FactReader) -> None:
        self._session = session
        self._identity = identity
        self._facts = facts
        self._incident_cache: dict[tuple[LocalKey, ...], list[tuple[Row, FactLinks]]] = {}

    def find(self, *, start_id: EntityId, end_id: EntityId, limit: int, out: list[PathItem]) -> None:
        """Append up to `limit` paths ordered by fact count then fact IDs."""
        if start_id == end_id:
            raise ValueError("start and end entities must be distinct")
        start, end = self._identity.group_of(entity_id=start_id), self._identity.group_of(entity_id=end_id)
        if start is None or end is None:
            self._session.note("unavailable")
            return
        routes = self._routes(start_id=start_id, end_id=end_id, start_members=start[1])
        for route in sorted(routes.values(), key=lambda hops: (len(hops), [hop.key[1] for hop in hops])):
            path = self._path_item(start_id=start_id, end_id=end_id, hops=route)
            if path is None:
                continue
            if len(out) >= limit:
                self._session.note("result_limit")
                return
            out.append(path)

    def _routes(
        self, *, start_id: EntityId, end_id: EntityId, start_members: tuple[LocalKey, ...]
    ) -> dict[tuple[FactKey, ...], list[_Hop]]:
        """Every one- or two-fact route from start to end, keyed by its facts so none repeats."""
        routes: dict[tuple[FactKey, ...], list[_Hop]] = {}
        for first_row, first_links in self._incident(members=start_members):
            roles = _first_role_by_entity(links=first_links)
            if start_id not in roles:
                continue
            if end_id in roles:
                hop = _Hop(
                    row=first_row, from_role=roles[start_id].role, to_role=roles[end_id].role, to_entity_id=end_id
                )
                routes[(hop.key,)] = [hop]
            for middle_id in sorted(set(roles) - {start_id, end_id}):
                self._extend_through(
                    routes=routes,
                    first=_Hop(
                        row=first_row,
                        from_role=roles[start_id].role,
                        to_role=roles[middle_id].role,
                        to_entity_id=EntityId(middle_id),
                    ),
                    middle=roles[middle_id],
                    end_id=end_id,
                )
        return routes

    def _extend_through(
        self,
        *,
        routes: dict[tuple[FactKey, ...], list[_Hop]],
        first: _Hop,
        middle: RoleLink,
        end_id: EntityId,
    ) -> None:
        """Add every second fact that joins the middle entity to the end."""
        members = self._identity.view(name_key=middle.normalized_name).groups[middle.entity_id]
        for second_row, second_links in self._incident(members=members):
            roles = _first_role_by_entity(links=second_links)
            if second_row["fact_id"] == first.row["fact_id"]:  # a path needs distinct fact IDs
                continue
            if middle.entity_id in roles and end_id in roles:
                second = _Hop(
                    row=second_row,
                    from_role=roles[middle.entity_id].role,
                    to_role=roles[end_id].role,
                    to_entity_id=end_id,
                )
                routes[(first.key, second.key)] = [first, second]

    def _incident(self, *, members: tuple[LocalKey, ...]) -> list[tuple[Row, FactLinks]]:
        """Visible facts of a group whose roles all resolve, within the expansion fan-out cap."""
        if members not in self._incident_cache:
            self._incident_cache[members] = self._read_incident(members=members)
        return self._incident_cache[members]

    def _read_incident(self, *, members: tuple[LocalKey, ...]) -> list[tuple[Row, FactLinks]]:
        """Read and resolve the facts of a group once."""
        rows = self._session.fetch(
            body=facts_of_members(members=list(members), relation=None), limit=MAX_EXPANSION_FANOUT + 1
        )
        if len(rows) > MAX_EXPANSION_FANOUT:
            self._session.note("fanout_limit")
        incident = []
        for row in rows[:MAX_EXPANSION_FANOUT]:
            links = self._facts.links(row=row)
            if links is not None:
                incident.append((row, links))
        return incident

    def _path_item(self, *, start_id: EntityId, end_id: EntityId, hops: list[_Hop]) -> PathItem | None:
        """Build a path whose every fact can be cited whole, or None."""
        facts = [self._facts.build(row=hop.row) for hop in hops]
        if any(fact is None for fact in facts):
            return None
        entity_ids = [start_id, *(hop.to_entity_id for hop in hops)]
        return PathItem(
            entity_ids=tuple(entity_ids),
            steps=tuple(
                PathStep(
                    from_entity_id=entity_ids[index],
                    from_role=hop.from_role,
                    fact=fact,
                    to_role=hop.to_role,
                    to_entity_id=hop.to_entity_id,
                )
                for index, (hop, fact) in enumerate(zip(hops, facts, strict=True))
                if fact is not None
            ),
        )


def _first_role_by_entity(*, links: FactLinks) -> dict[str, RoleLink]:
    """Map each entity of a fact to the first role it fills, so an n-ary fact counts once."""
    first: dict[str, RoleLink] = {}
    for link in links.roles:
        first.setdefault(link.entity_id, link)
    return first
