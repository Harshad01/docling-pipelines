# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""`find_entities`: visible names and aliases matched as literal normalized substrings."""

from __future__ import annotations

import json

from docpipe.core.operators.graph.adapters.file.identity_reader import IdentityReader, NameView
from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, Row
from docpipe.core.operators.graph.adapters.file.read_sql import aliases_matching, name_keys_matching
from docpipe.core.operators.graph.adapters.file.source_reader import SourceReader
from docpipe.core.operators.graph.domain.identity import LocalKey, normalize_name
from docpipe.core.operators.graph.domain.read_contract import EntityAlias, EntityItem, EntitySourceRef


def lookup_entities(
    *,
    session: ReadSession,
    sources: SourceReader,
    identity: IdentityReader,
    name: str,
    entity_type: str | None,
) -> list[EntityItem]:
    """Return every visible entity whose name or alias contains `name`, ordered by entity ID."""
    needle = normalize_name(name)
    wanted_type = None if entity_type is None else normalize_name(entity_type)
    items: list[EntityItem] = []
    for row in session.fetch(body=name_keys_matching(needle=needle)):
        view = identity.view(name_key=row["name_key"])
        aliases = _matched_aliases(session=session, sources=sources, view=view, needle=needle)
        name_matches = needle in view.normalized_name
        for entity_id, members in view.groups.items():
            first = view.entities[members[0]]
            matched = tuple(alias for member in members for alias in aliases.get(member, ()))
            if (name_matches or matched) and (
                wanted_type is None or normalize_name(first["entity_type"] or "") == wanted_type
            ):
                items.append(
                    EntityItem(
                        entity_id=entity_id,
                        name=first["name"],
                        entity_type=first["entity_type"],
                        matched_aliases=matched,
                        sources=_source_refs(view=view, members=members),
                    )
                )
    return sorted(items, key=lambda item: item.entity_id)


def _matched_aliases(
    *, session: ReadSession, sources: SourceReader, view: NameView, needle: str
) -> dict[LocalKey, tuple[EntityAlias, ...]]:
    """Group the matching aliases of one name by the local entity they belong to."""
    matched: dict[LocalKey, list[EntityAlias]] = {}
    rows = session.fetch(body=aliases_matching(name_key=view.normalized_name, needle=needle))
    sources.load_proofs(keys=((row["document_id"], row["chunk_sequence"]) for row in rows))
    for row in rows:
        if sources.proven_chunk(document_id=row["document_id"], sequence=row["chunk_sequence"]) is None:
            continue
        matched.setdefault((row["document_id"], row["local_id"]), []).append(_alias_of(row=row))
    return {member: tuple(aliases) for member, aliases in matched.items()}


def _alias_of(*, row: Row) -> EntityAlias:
    """Build the public alias reference of a stored alias row."""
    return EntityAlias(
        short_name=row["short_name"],
        full_name=row["full_name"],
        document_id=row["document_id"],
        chunk_sequence_number=row["chunk_sequence"],
        quote=row["quote"],
        quote_start=row["quote_start"],
        quote_end=row["quote_end"],
        source_refs=tuple(json.loads(row["source_refs_json"])),
    )


def _source_refs(*, view: NameView, members: tuple[LocalKey, ...]) -> tuple[EntitySourceRef, ...]:
    """List the proved mentions of a group as source references."""
    return tuple(
        EntitySourceRef(
            document_id=row["document_id"],
            chunk_sequence_number=row["chunk_sequence"],
            quote=row["quote"],
            quote_start=row["quote_start"],
            quote_end=row["quote_end"],
            source_refs=tuple(json.loads(row["source_refs_json"])),
        )
        for member in members
        for row in view.mentions.get(member, ())
    )
