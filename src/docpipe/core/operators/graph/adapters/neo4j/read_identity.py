# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Caller-visible entity identities for one Neo4j read."""

import json
from collections import defaultdict
from dataclasses import dataclass

from docpipe.core.operators.graph.adapters.neo4j import read_queries as cypher
from docpipe.core.operators.graph.adapters.neo4j.read_session import ReadSession, Row
from docpipe.core.operators.graph.domain.identity import LocalKey, normalize_name
from docpipe.core.operators.graph.domain.read_contract import (
    EntityAlias,
    EntityId,
    EntityItem,
    EntitySourceRef,
    projected_entity_id,
)
from docpipe.core.operators.graph.domain.visible_identity import (
    IdentityMention,
    IdentitySupport,
    SupportEndpoint,
    project_visible_identity,
)


def _member(row: Row) -> LocalKey:
    """Keep producer-local IDs scoped to their source document."""
    return row["document_id"], row["local_id"]


def _source(row: Row) -> EntitySourceRef:
    """Preserve the stored mention span and source references."""
    return EntitySourceRef(
        document_id=row["document_id"],
        chunk_sequence_number=row["sequence"],
        quote=row["quote"],
        quote_start=row.get("quote_start"),
        quote_end=row.get("quote_end"),
        source_refs=tuple(json.loads(row["source_refs_json"])),
    )


def _alias(row: Row) -> EntityAlias:
    """Keep the alias tied to the source that defines it."""
    source = _source(row)
    return EntityAlias(
        short_name=row["short_name"],
        full_name=row["full_name"],
        document_id=source.document_id,
        chunk_sequence_number=source.chunk_sequence_number,
        quote=source.quote,
        quote_start=source.quote_start,
        quote_end=source.quote_end,
        source_refs=source.source_refs,
    )


def _endpoint(*, row: Row, side: str) -> SupportEndpoint:
    """Use the specific revision and chunk recorded when scoring the link."""
    return SupportEndpoint(
        member=(row[f"document_{side}"], row[f"local_{side}"]),
        revision=row[f"revision_{side}"],
        chunk_sequence_number=row[f"chunk_{side}"],
    )


@dataclass(kw_only=True)
class NameProjection:
    """Visible IDs and proved mentions for one normalized name."""

    ids: dict[LocalKey, EntityId]
    mentions: dict[LocalKey, list[EntitySourceRef]]


class ReadIdentity:
    """Reuse name projections within this call so every tool step agrees on IDs."""

    def __init__(self, session: ReadSession) -> None:
        self._session = session
        self._names: dict[str, NameProjection] = {}
        self._members: dict[EntityId, list[LocalKey]] = defaultdict(list)

    def lookup(self, *, name: str, entity_type: str | None) -> list[EntityItem]:
        """Match names and aliases using the writer's Unicode normalization."""
        needle = normalize_name(name)
        locals_, _ = self._session.rows(query=cypher.LOCALS, name_keys=None, needle=needle)
        aliases, _ = self._session.rows(query=cypher.ALIASES)
        aliases = [
            row
            for row in aliases
            if needle in normalize_name(row["short_name"]) or needle in normalize_name(row["full_name"])
        ]
        alias_names = {row["name_key"] for row in aliases} - {row["name_key"] for row in locals_}
        if alias_names:
            alias_locals, _ = self._session.rows(query=cypher.LOCALS, name_keys=sorted(alias_names), needle=None)
            locals_.extend(alias_locals)
        by_member: dict[LocalKey, list[EntityAlias]] = defaultdict(list)
        self._load_sources(aliases)
        for row in aliases:
            if self._proved(row):
                by_member[_member(row)].append(_alias(row))
        matches: dict[EntityId, EntityItem] = {}
        for row in sorted(locals_, key=_member):
            if needle not in row["name_key"] and _member(row) not in by_member:
                continue
            if entity_type is not None and normalize_name(row.get("entity_type") or "") != normalize_name(entity_type):
                continue
            entity_id = self.resolve(name_key=row["name_key"], member=_member(row))
            if entity_id is not None and entity_id not in matches:
                matches[entity_id] = self._item(row=row, entity_id=entity_id, aliases=by_member)
        return [matches[entity_id] for entity_id in sorted(matches)]

    def locate(self, entity_ids: set[EntityId]) -> None:
        """Find candidate group roots by deriving each scoped local record's possible ID."""
        if entity_ids <= self._members.keys():
            return
        rows, _ = self._session.rows(query=cypher.LOCALS, name_keys=None, needle=None)
        for row in rows:
            member = _member(row)
            key = row["name_key"]
            possible = projected_entity_id(namespace=self._session.scope.namespace, name_key=key, members=(member,))
            if possible in entity_ids:
                self.resolve(name_key=key, member=member)

    def resolve(self, *, name_key: str, member: LocalKey) -> EntityId | None:
        """Resolve a visible local mention without consulting the stored merged node."""
        if name_key not in self._names:
            self._names[name_key] = self._project(name_key)
        return self._names[name_key].ids.get(member)

    def members(self, entity_id: EntityId) -> list[LocalKey]:
        """Return the source-local members that can participate in role queries."""
        return self._members.get(entity_id, [])

    def _item(self, *, row: Row, entity_id: EntityId, aliases: dict[LocalKey, list[EntityAlias]]) -> EntityItem:
        """Choose display fields from a matching visible source and keep group evidence."""
        members = self.members(entity_id)
        mentions = self._names[row["name_key"]].mentions
        return EntityItem(
            entity_id=entity_id,
            name=row["name"],
            entity_type=row.get("entity_type"),
            matched_aliases=tuple(alias for member in members for alias in aliases.get(member, ())),
            sources=tuple(source for member in members for source in mentions[member]),
        )

    def _project(self, name_key: str) -> NameProjection:
        """Require complete direct support and exact proofs for both scored chunks."""
        mentions, revisions, complete = self._mentions(name_key)
        if not complete or not mentions:
            return NameProjection(ids={}, mentions={})
        rows, complete = self._session.rows(query=cypher.SUPPORT, name_key=name_key)
        if not complete:
            return NameProjection(ids={}, mentions={})
        supports = [
            IdentitySupport(left=_endpoint(row=row, side="a"), right=_endpoint(row=row, side="b")) for row in rows
        ]
        self._session.load_chunks(
            keys=(
                (endpoint.member[0], endpoint.chunk_sequence_number)
                for support in supports
                for endpoint in (support.left, support.right)
            )
        )
        proved = set()
        for support in supports:
            for endpoint in (support.left, support.right):
                if self._support_chunk(endpoint):
                    proved.add(endpoint)
        stop = "deadline" if "deadline" in self._session.reasons else "candidate_limit"
        interrupted = stop in self._session.reasons
        projection = project_visible_identity(
            namespace=self._session.scope.namespace,
            name_key=name_key,
            mentions=[
                IdentityMention(member=member, quote_start=sources[0].quote_start, quote_end=sources[0].quote_end)
                for member, sources in mentions.items()
            ],
            scoped_revisions=revisions,
            supports=supports,
            chunk_is_proved=proved.__contains__,
            incomplete_members=dict.fromkeys(mentions, stop) if interrupted else {},
        )
        self._session.reasons.extend(projection.reasons)
        for member, entity_id in sorted(projection.entity_ids.items()):
            self._members[entity_id].append(member)
        return NameProjection(ids=dict(projection.entity_ids), mentions=mentions)

    def _mentions(self, name_key: str) -> tuple[dict[LocalKey, list[EntitySourceRef]], dict[str, str | None], bool]:
        """Keep unproved candidate revisions distinct from documents outside scope."""
        rows, complete = self._session.rows(query=cypher.MENTIONS, name_key=name_key)
        mentions: dict[LocalKey, list[EntitySourceRef]] = defaultdict(list)
        revisions: dict[str, str | None] = {}
        if complete:
            self._load_sources(rows)
            for row in rows:
                document = row["document_id"]
                revisions.setdefault(document, None)
                if self._proved(row):
                    revisions[document] = row["revision"]
                    mentions[_member(row)].append(_source(row))
        return mentions, revisions, complete

    def _load_sources(self, rows: list[Row]) -> None:
        """Prove the chunks of many name or alias sources together."""
        self._session.load_chunks(keys=((row["document_id"], row["sequence"]) for row in rows))

    def _support_chunk(self, endpoint: SupportEndpoint) -> bool:
        """Check the scoring chunk of one side of a support row."""
        return (
            self._session.chunk(
                document=endpoint.member[0], sequence=endpoint.chunk_sequence_number, revision=endpoint.revision
            )
            is not None
        )

    def _proved(self, row: Row) -> bool:
        """Match a name or alias source to its authorised chunk."""
        return (
            self._session.chunk(document=row["document_id"], sequence=row["sequence"], revision=row["revision"])
            is not None
        )
