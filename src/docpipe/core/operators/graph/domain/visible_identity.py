# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Project caller-visible identity from scoped mentions and stored support rows."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from docpipe.core.operators.graph.domain.identity import LocalKey
from docpipe.core.operators.graph.domain.read_contract import (
    CallDeadline,
    EntityId,
    ReasonCode,
    RecordBudget,
    group_visible_cliques,
    merge_reasons,
)


@dataclass(frozen=True, kw_only=True)
class IdentityMention:
    """A local entity and the span that locates its mention in a source chunk."""

    member: LocalKey
    quote_start: int | None
    quote_end: int | None


@dataclass(frozen=True, kw_only=True)
class SupportEndpoint:
    """One member and the recorded revision and chunk used to score it."""

    member: LocalKey
    revision: str | None
    chunk_sequence_number: int


@dataclass(frozen=True, kw_only=True)
class IdentitySupport:
    """The two scoring chunks recorded for one direct identity support row."""

    left: SupportEndpoint
    right: SupportEndpoint


@dataclass(frozen=True, kw_only=True)
class IdentityProjection:
    """Projected IDs and visible members withheld because support is incomplete."""

    entity_ids: Mapping[LocalKey, EntityId]
    omitted: frozenset[LocalKey]
    reasons: tuple[ReasonCode, ...]

    @property
    def incomplete(self) -> bool:
        """Whether coverage lost support or source evidence."""
        return bool(self.reasons)


def combine_projections(projections: Iterable[IdentityProjection]) -> IdentityProjection:
    """Merge the per-name projections that one fact's roles and anchor span."""
    entity_ids: dict[LocalKey, EntityId] = {}
    omitted: set[LocalKey] = set()
    reason_groups = []
    for projection in projections:
        entity_ids.update(projection.entity_ids)
        omitted |= projection.omitted
        reason_groups.append(projection.reasons)
    return IdentityProjection(entity_ids=entity_ids, omitted=frozenset(omitted), reasons=merge_reasons(*reason_groups))


def resolve_required_entity_ids(
    *, projection: IdentityProjection, entities: Iterable[LocalKey]
) -> tuple[EntityId, ...] | None:
    """Resolve ordered roles and an entity anchor together, or withhold the fact."""
    resolved = []
    for member in entities:
        entity_id = projection.entity_ids.get(member)
        if entity_id is None:
            return None
        resolved.append(entity_id)
    return tuple(resolved)


def support_read_stop(*, budget: RecordBudget, deadline: CallDeadline) -> ReasonCode | None:
    """Check before a needed graph row. The adapter charges each row it actually fetched."""
    if deadline.expired():
        return "deadline"
    if budget.remaining == 0:
        return "candidate_limit"
    return None


def project_visible_identity(
    *,
    namespace: str,
    name_key: str,
    mentions: Iterable[IdentityMention],
    scoped_revisions: Mapping[str, str | None],
    supports: Iterable[IdentitySupport],
    chunk_is_proved: Callable[[SupportEndpoint], bool],
    incomplete_members: Mapping[LocalKey, ReasonCode],
) -> IdentityProjection:
    """Project one normalized name after unioning independently authorized sets.

    Absent documents are out of scope. A present None revision means an eligible document could
    not be proved. The adapter supplies scoped mentions, completed scoring-chunk proofs and the
    first stop reason for each member whose incident support could not be fully read or checked.
    """
    members = {
        mention.member
        for mention in mentions
        if mention.quote_start is not None
        and mention.quote_end is not None
        and scoped_revisions.get(mention.member[0]) is not None
    }
    links, unproved, failed_proof = _qualifying_links(
        members=members, scoped_revisions=scoped_revisions, supports=supports, chunk_is_proved=chunk_is_proved
    )
    omitted = (members & incomplete_members.keys()) | unproved
    _omit_connected(links=links, omitted=omitted)
    groups = group_visible_cliques(
        namespace=namespace, name_key=name_key, members=members - omitted, direct_pairs=links
    )
    reasons = merge_reasons(incomplete_members.values(), ("source_unavailable",) if unproved or failed_proof else ())
    return IdentityProjection(
        entity_ids={member: entity_id for entity_id, group in groups for member in group},
        omitted=frozenset(omitted),
        reasons=reasons,
    )


def _qualifying_links(
    *,
    members: set[LocalKey],
    scoped_revisions: Mapping[str, str | None],
    supports: Iterable[IdentitySupport],
    chunk_is_proved: Callable[[SupportEndpoint], bool],
) -> tuple[list[tuple[LocalKey, LocalKey]], set[LocalKey], bool]:
    """Find links and distinguish unproved revisions from failed scoring chunks."""
    links = []
    unproved: set[LocalKey] = set()
    failed_proof = False
    for support in supports:
        left, right = support.left.member, support.right.member
        if left == right or members.isdisjoint((left, right)):
            continue
        if left[0] not in scoped_revisions or right[0] not in scoped_revisions:
            continue
        # Must run before the unproved check: a stale row is discarded even if its partner is unprovable.
        if _is_stale_row(support=support, scoped_revisions=scoped_revisions):
            continue
        if scoped_revisions[left[0]] is None or scoped_revisions[right[0]] is None:
            unproved.update(members.intersection((left, right)))
            continue
        # Must run after the unproved check: an unprovable partner is never in members.
        if left not in members or right not in members:
            continue
        if chunk_is_proved(support.left) and chunk_is_proved(support.right):
            links.append((left, right))
        else:
            failed_proof = True
    return links, unproved, failed_proof


def _is_stale_row(*, support: IdentitySupport, scoped_revisions: Mapping[str, str | None]) -> bool:
    """Whether a side was scored against an older revision than the one now proved."""
    for endpoint in (support.left, support.right):
        proved_revision = scoped_revisions[endpoint.member[0]]
        if proved_revision is not None and proved_revision != endpoint.revision:
            return True
    return False


def _omit_connected(*, links: Iterable[tuple[LocalKey, LocalKey]], omitted: set[LocalKey]) -> None:
    """Withhold the whole component if missing support could change its grouping."""
    if not omitted:
        return
    adjacency: dict[LocalKey, set[LocalKey]] = defaultdict(set)
    for left, right in links:
        adjacency[left].add(right)
        adjacency[right].add(left)
    pending = list(omitted)
    while pending:
        neighbors = adjacency[pending.pop()] - omitted
        omitted.update(neighbors)
        pending.extend(neighbors)
