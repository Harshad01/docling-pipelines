# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Caller-visible entity groups of one normalized name, with their projected IDs."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from docpipe.core.operators.graph.adapters.file.read_session import ReadSession, Row
from docpipe.core.operators.graph.adapters.file.read_sql import (
    entity_by_projected_id,
    local_entities_named,
    located_mentions_named,
    support_named,
)
from docpipe.core.operators.graph.adapters.file.source_reader import SourceReader
from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.read_contract import EntityId
from docpipe.core.operators.graph.domain.visible_identity import (
    IdentityMention,
    IdentityProjection,
    IdentitySupport,
    SupportEndpoint,
    project_visible_identity,
)


@dataclass(frozen=True, kw_only=True)
class NameView:
    """The visible groups of one normalized name.

    `mentions` holds only located mentions whose chunk passed the binding proof.
    """

    normalized_name: str
    projection: IdentityProjection
    entities: Mapping[LocalKey, Row]
    mentions: Mapping[LocalKey, tuple[Row, ...]]

    @property
    def groups(self) -> dict[EntityId, tuple[LocalKey, ...]]:
        """Members of each projected group, smallest member first."""
        grouped: dict[EntityId, list[LocalKey]] = defaultdict(list)
        for member, entity_id in self.projection.entity_ids.items():
            grouped[entity_id].append(member)
        return {entity_id: tuple(sorted(members)) for entity_id, members in grouped.items()}


class IdentityReader:
    """Projects entity identity from the caller's visible mentions and stored support rows.

    The stored merged ID is never read. A group is built per normalized name and kept for the call.
    """

    def __init__(self, *, session: ReadSession, sources: SourceReader) -> None:
        self._session = session
        self._sources = sources
        self._views: dict[str, NameView] = {}

    def view(self, *, name_key: str) -> NameView:
        """Project the visible groups of one normalized name."""
        if name_key not in self._views:
            self._views[name_key] = self._project(name_key=name_key)
        return self._views[name_key]

    def group_of(self, *, entity_id: str) -> tuple[NameView, tuple[LocalKey, ...]] | None:
        """Find the visible group whose projected ID is `entity_id`, or None."""
        for row in self._session.fetch(body=entity_by_projected_id(entity_id=entity_id)):
            view = self.view(name_key=row["name_key"])
            members = view.groups.get(EntityId(entity_id))
            if members is not None:
                return view, members
        return None

    def _project(self, *, name_key: str) -> NameView:
        """Read members, mentions and support, then project the visible groups."""
        entities = {
            (row["document_id"], row["local_id"]): row
            for row in self._session.fetch(body=local_entities_named(name_key=name_key))
        }
        mentions = self._proved_mentions(name_key=name_key)
        support_rows = self._session.fetch(body=support_named(name_key=name_key))
        documents = self._sources.documents(
            document_ids=sorted(
                {member[0] for member in entities} | {row[f"document_{side}"] for row in support_rows for side in "ab"}
            )
        )
        supports = [
            IdentitySupport(left=self._endpoint(row=row, side="a"), right=self._endpoint(row=row, side="b"))
            for row in support_rows
        ]
        scoped_revisions = {
            document_id: document.source_revision if document.grants else None
            for document_id, document in documents.items()
            if document is not None
        }
        # The projection skips outdated and hidden links, so their chunks must not cost records or add a reason.
        for_projection = [
            (support.left, support.right)
            for support in supports
            if all(
                side.member in mentions and side.revision == scoped_revisions[side.member[0]]
                for side in (support.left, support.right)
            )
        ]
        self._sources.load_proofs(
            keys=((side.member[0], side.chunk_sequence_number) for sides in for_projection for side in sides)
        )
        projection = project_visible_identity(
            namespace=self._session.scope.namespace,
            name_key=name_key,
            mentions=[
                IdentityMention(member=member, quote_start=row["quote_start"], quote_end=row["quote_end"])
                for member, rows in mentions.items()
                for row in rows
            ],
            scoped_revisions=scoped_revisions,
            supports=supports,
            chunk_is_proved=lambda endpoint: (
                self._sources.proven_chunk(document_id=endpoint.member[0], sequence=endpoint.chunk_sequence_number)
                is not None
            ),
            incomplete_members={},
        )
        for reason in projection.reasons:
            self._session.note(reason)
        return NameView(normalized_name=name_key, projection=projection, entities=entities, mentions=mentions)

    def _proved_mentions(self, *, name_key: str) -> dict[LocalKey, tuple[Row, ...]]:
        """Located mentions of one name whose chunk passed the binding proof."""
        proved: dict[LocalKey, list[Row]] = defaultdict(list)
        rows = self._session.fetch(body=located_mentions_named(name_key=name_key))
        self._sources.load_proofs(keys=((row["document_id"], row["chunk_sequence"]) for row in rows))
        for row in rows:
            if self._sources.proven_chunk(document_id=row["document_id"], sequence=row["chunk_sequence"]) is not None:
                proved[(row["document_id"], row["local_id"])].append(row)
        return {member: tuple(rows) for member, rows in proved.items()}

    @staticmethod
    def _endpoint(*, row: Row, side: str) -> SupportEndpoint:
        """Build one side of a stored support row."""
        return SupportEndpoint(
            member=(row[f"document_{side}"], row[f"local_{side}"]),
            revision=row[f"revision_{side}"],
            chunk_sequence_number=row[f"chunk_{side}"],
        )
