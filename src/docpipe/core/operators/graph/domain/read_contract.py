# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pure domain contract shared by graph read ports, backend adapters, and tool dispatch.

Stored column names ``sequence`` (chunk rows) and ``chunk_sequence`` (mention and grounding
rows) are exposed as ``chunk_sequence_number`` at the read-port boundary.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal, NewType

from docpipe.core.operators.graph.domain.identity import LocalKey, canonical_entity_id
from docpipe.core.operators.graph.domain.models import CONTENT_REVISION_PREFIX
from docpipe.core.operators.graph.domain.projection import (
    ACL_PROTECTED,
    ACL_UNKNOWN,
    ACL_UNPROTECTED,
    SetGrant,
)

__all__ = [
    "ACL_PROTECTED",
    "ACL_UNKNOWN",
    "ACL_UNPROTECTED",
    "ANCHOR_KINDS",
    "DEFAULT_CHUNK_NEIGHBORS",
    "DEFAULT_EXPAND_ENTITY_LIMIT",
    "DEFAULT_FIND_ENTITIES_LIMIT",
    "DEFAULT_FIND_PATH_LIMIT",
    "EXTRACTION_SOURCES",
    "GRAPH_TOOL_NAMES",
    "MAX_CALL_DEADLINE_SECONDS",
    "MAX_CHUNK_CONTEXT_ENTITIES",
    "MAX_CHUNK_CONTEXT_FACTS",
    "MAX_CHUNK_ITEMS",
    "MAX_CHUNK_NEIGHBORS",
    "MAX_CHUNK_REFS_INPUT",
    "MAX_EXPAND_ENTITY_LIMIT",
    "MAX_EXPANSION_FANOUT",
    "MAX_FACT_IDS_INPUT",
    "MAX_FACT_SEARCH_LIMIT",
    "MAX_FIND_ENTITIES_LIMIT",
    "MAX_FIND_PATH_LIMIT",
    "MAX_GET_FACTS_LIMIT",
    "MAX_ID_LENGTH",
    "MAX_LIBRARY_DOCUMENTS",
    "MAX_LIBRARY_SETS",
    "MAX_NAME_LENGTH",
    "MAX_PATH_FACTS",
    "MAX_SYNTHESIS_CHARS",
    "MAX_TOOL_RESULT_CHARS",
    "REASON_CODES",
    "RECORD_BUDGET_LIMIT",
    "AnchorKind",
    "CallDeadline",
    "ChunkItem",
    "ChunkRef",
    "DocumentId",
    "EntityAlias",
    "EntityId",
    "EntityItem",
    "EntitySourceRef",
    "EvidenceEntry",
    "ExtractionSource",
    "FactIds",
    "FactRole",
    "FactSelector",
    "GraphCallName",
    "GraphFact",
    "GraphId",
    "GraphToolName",
    "MembershipCandidate",
    "PathItem",
    "PathStep",
    "ReadEnvelope",
    "ReadScope",
    "ReasonCode",
    "RecordBudget",
    "SetGrant",
    "SourceGrant",
    "group_visible_cliques",
    "merge_reasons",
    "path_sort_key",
    "projected_entity_id",
]

ReasonCode = Literal[
    "result_limit",
    "fanout_limit",
    "candidate_limit",
    "output_limit",
    "deadline",
    "unavailable",
    "source_unavailable",
]
REASON_CODES: tuple[ReasonCode, ...] = (
    "result_limit",
    "fanout_limit",
    "candidate_limit",
    "output_limit",
    "deadline",
    "unavailable",
    "source_unavailable",
)

GraphToolName = Literal[
    "find_entities",
    "expand_entity",
    "find_path",
    "get_facts",
    "get_chunk_context",
]
# `search_facts` runs inside `vector_search`; the model cannot call it on its own.
GraphCallName = Literal[GraphToolName, "search_facts"]
GRAPH_TOOL_NAMES: tuple[GraphToolName, ...] = (
    "find_entities",
    "expand_entity",
    "find_path",
    "get_facts",
    "get_chunk_context",
)

AnchorKind = Literal["entity", "document"]
ANCHOR_KINDS: tuple[AnchorKind, ...] = ("entity", "document")

ExtractionSource = Literal["structure", "open_llm", "schema_llm"]
EXTRACTION_SOURCES: tuple[ExtractionSource, ...] = ("structure", "open_llm", "schema_llm")

GraphId = NewType("GraphId", str)
EntityId = NewType("EntityId", str)

MAX_ID_LENGTH = 256
MAX_NAME_LENGTH = 512

DEFAULT_FIND_ENTITIES_LIMIT = 20
MAX_FIND_ENTITIES_LIMIT = 50
DEFAULT_EXPAND_ENTITY_LIMIT = 20
MAX_EXPAND_ENTITY_LIMIT = 50
MAX_GET_FACTS_LIMIT = 50
MAX_FACT_SEARCH_LIMIT = 6
# Ranked rows a search may look at, so matches without a proved source do not leave the result short.
FACT_SEARCH_CANDIDATES = 60
DEFAULT_FIND_PATH_LIMIT = 5
MAX_FIND_PATH_LIMIT = 20
MAX_PATH_FACTS = 2

MAX_FACT_IDS_INPUT = 50
MAX_CHUNK_REFS_INPUT = 10
DEFAULT_CHUNK_NEIGHBORS = 0
MAX_CHUNK_NEIGHBORS = 2
MAX_CHUNK_ITEMS = 50
MAX_CHUNK_CONTEXT_FACTS = 50
MAX_CHUNK_CONTEXT_ENTITIES = 50
MAX_EXPANSION_FANOUT = 100

# Guards memory only. Finding one entity by ID reads every entity of a library, so this must fit the largest library.
RECORD_BUDGET_LIMIT = 50_000
MAX_CALL_DEADLINE_SECONDS = 5.0
MAX_TOOL_RESULT_CHARS = 8000
MAX_SYNTHESIS_CHARS = 30000

MAX_LIBRARY_SETS = 20
MAX_LIBRARY_DOCUMENTS = 2000


def _require_nonempty_str(*, value: object, field_name: str) -> str:
    """Validate a nonempty, non-blank string with no length cap."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a nonempty string")
    return value


def _require_bounded_str(*, value: object, field_name: str, max_length: int) -> str:
    """Validate a nonempty, non-blank string within ``max_length``."""
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"{field_name} must be a nonempty string of at most {max_length} characters")
    return value


def _require_non_negative_int(*, value: object, field_name: str) -> int:
    """Validate a non-negative integer, rejecting booleans."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be an integer >= 0 (not a boolean)")
    return value


def _is_valid_content_revision(*, value: object) -> bool:
    """Return True for a ``content:`` revision carrying a nonempty suffix."""
    return (
        isinstance(value, str)
        and value.startswith(CONTENT_REVISION_PREFIX)
        and bool(value[len(CONTENT_REVISION_PREFIX) :].strip())
    )


def _require_content_revision(*, value: object) -> str:
    """Validate a content revision carrying a nonempty suffix after ``content:``."""
    if not _is_valid_content_revision(value=value):
        raise ValueError(f"source_revision must start with {CONTENT_REVISION_PREFIX!r} followed by a nonempty value")
    return str(value)


@dataclass(frozen=True, kw_only=True)
class MembershipCandidate:
    """Pre-proof scope candidate associating a document revision with a known-state set."""

    set_id: str
    acl_state: str
    document_id: str
    source_revision: str

    def __post_init__(self) -> None:
        _require_nonempty_str(value=self.set_id, field_name="set_id")
        if self.acl_state not in (ACL_PROTECTED, ACL_UNPROTECTED):
            raise ValueError(f"acl_state must be {ACL_PROTECTED!r} or {ACL_UNPROTECTED!r}")
        _require_nonempty_str(value=self.document_id, field_name="document_id")
        _require_content_revision(value=self.source_revision)


@dataclass(frozen=True, kw_only=True)
class SourceGrant:
    """Grant created only at the proof boundary after ACL, exact revision, and chunk binding pass."""

    set_id: str
    document_id: str
    source_revision: str

    def __post_init__(self) -> None:
        _require_nonempty_str(value=self.set_id, field_name="set_id")
        _require_nonempty_str(value=self.document_id, field_name="document_id")
        _require_content_revision(value=self.source_revision)


@dataclass(frozen=True, kw_only=True)
class ReadScope:
    """Trusted per-call visibility scope carrying each contributing set's grant and document allowlist."""

    library_id: str
    caller: str
    namespace: str
    grants: tuple[SetGrant, ...]

    def __post_init__(self) -> None:
        _require_nonempty_str(value=self.library_id, field_name="library_id")
        _require_nonempty_str(value=self.caller, field_name="caller")
        # Trusted namespace values match the writer contract, which has no 256-character cap.
        if not isinstance(self.namespace, str) or not self.namespace.strip() or ":" in self.namespace:
            raise ValueError("namespace must be a nonempty string without ':'")

    @property
    def active_grants(self) -> tuple[SetGrant, ...]:
        """Return grants with known ACL state (``protected`` or ``unprotected``)."""
        return tuple(grant for grant in self.grants if grant.acl_state in (ACL_PROTECTED, ACL_UNPROTECTED))

    def membership_candidates(self, *, document_id: str) -> tuple[MembershipCandidate, ...]:
        """Return pre-proof candidates carrying a valid content revision for ``document_id``."""
        found: list[MembershipCandidate] = []
        for grant in self.active_grants:
            revision = grant.documents.get(document_id)
            if revision is not None and _is_valid_content_revision(value=revision):
                found.append(
                    MembershipCandidate(
                        set_id=grant.set_id,
                        acl_state=grant.acl_state,
                        document_id=document_id,
                        source_revision=revision,
                    )
                )
        return tuple(found)

    def grants_by_document(self) -> dict[str, tuple[SetGrant, ...]]:
        """Map each allowlisted document ID to the known-state sets that grant it.

        Returns raw membership, including revisions that ``membership_candidates()`` rejects.
        """
        grouped: dict[str, list[SetGrant]] = defaultdict(list)
        for grant in self.active_grants:
            for document_id in grant.documents:
                grouped[document_id].append(grant)
        return {document_id: tuple(items) for document_id, items in sorted(grouped.items())}


@dataclass(frozen=True, init=False)
class CallDeadline:
    """Monotonic deadline shared across scope checks, graph reads, and source hydration.

    Construct instances via ``CallDeadline.start()``; direct construction is rejected
    so every deadline enforces ``MAX_CALL_DEADLINE_SECONDS``.
    """

    expires_at: float

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise TypeError("CallDeadline must be constructed via CallDeadline.start()")

    @classmethod
    def start(
        cls,
        *,
        remaining_seconds: float | None = None,
        max_seconds: float = MAX_CALL_DEADLINE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> CallDeadline:
        """Create a deadline capped at ``min(max_seconds, remaining_seconds)``."""
        if (
            isinstance(max_seconds, bool)
            or not isinstance(max_seconds, (int, float))
            or not math.isfinite(max_seconds)
            or max_seconds < 0
            or max_seconds > MAX_CALL_DEADLINE_SECONDS
        ):
            raise ValueError(f"max_seconds must be a finite number between 0 and {MAX_CALL_DEADLINE_SECONDS}")
        if remaining_seconds is not None and (
            isinstance(remaining_seconds, bool)
            or not isinstance(remaining_seconds, (int, float))
            or math.isnan(remaining_seconds)
        ):
            raise ValueError("remaining_seconds must be a number (not NaN or a boolean)")
        effective = max_seconds if remaining_seconds is None else min(max_seconds, remaining_seconds)
        deadline = object.__new__(cls)
        object.__setattr__(deadline, "expires_at", clock() + max(0.0, effective))
        return deadline

    def remaining(self, *, clock: Callable[[], float] = time.monotonic) -> float:
        """Return seconds left, clamped at zero."""
        return max(0.0, self.expires_at - clock())

    def expired(self, *, clock: Callable[[], float] = time.monotonic) -> bool:
        """Return True once the deadline has been reached."""
        return self.remaining(clock=clock) <= 0.0


class RecordBudget:
    """Shared per-call counter charging one unit per fetched graph record row.

    Rows hidden by scope predicates are never fetched or charged. Fetched rows that
    subsequently fail the source proof are charged. Membership inventory, source
    hydration, and serialization are not charged.
    """

    __slots__ = ("_limit", "_used")

    def __init__(self, *, limit: int = RECORD_BUDGET_LIMIT, used: int = 0) -> None:
        _require_non_negative_int(value=limit, field_name="limit")
        if limit > RECORD_BUDGET_LIMIT:
            raise ValueError(f"limit must be at most {RECORD_BUDGET_LIMIT}")
        _require_non_negative_int(value=used, field_name="used")
        if used > limit:
            raise ValueError("used must be <= limit")
        self._limit = limit
        self._used = used

    @property
    def limit(self) -> int:
        """Maximum rows allowed for this call."""
        return self._limit

    @property
    def used(self) -> int:
        """Rows charged so far."""
        return self._used

    @property
    def remaining(self) -> int:
        """Return units left before exceeding ``limit``."""
        return max(0, self._limit - self._used)

    def charge(self, *, rows: int = 1) -> bool:
        """Charge ``rows`` units if they fit within ``limit``; otherwise leave ``used`` unchanged."""
        _require_non_negative_int(value=rows, field_name="rows")
        if self._used + rows > self._limit:
            return False
        self._used += rows
        return True


@dataclass(frozen=True)
class FactIds:
    """Fact-ID selector for ``get_facts``."""

    fact_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.fact_ids, (list, tuple)):
            raise ValueError("fact_ids must be a list or tuple of strings")
        if isinstance(self.fact_ids, list):
            object.__setattr__(self, "fact_ids", tuple(self.fact_ids))
        if not 1 <= len(self.fact_ids) <= MAX_FACT_IDS_INPUT:
            raise ValueError(f"fact_ids must contain between 1 and {MAX_FACT_IDS_INPUT} items")
        for fact_id in self.fact_ids:
            _require_bounded_str(value=fact_id, field_name="fact_id", max_length=MAX_ID_LENGTH)
        if len(set(self.fact_ids)) != len(self.fact_ids):
            raise ValueError("fact_ids must be unique")


@dataclass(frozen=True)
class DocumentId:
    """Owning-document selector for ``get_facts``."""

    document_id: str

    def __post_init__(self) -> None:
        _require_bounded_str(value=self.document_id, field_name="document_id", max_length=MAX_ID_LENGTH)


FactSelector = FactIds | DocumentId


@dataclass(frozen=True, kw_only=True)
class ChunkRef:
    """Exact graph chunk reference matching a stored document and chunk sequence."""

    document_id: str
    chunk_sequence_number: int

    def __post_init__(self) -> None:
        _require_bounded_str(value=self.document_id, field_name="document_id", max_length=MAX_ID_LENGTH)
        _require_non_negative_int(value=self.chunk_sequence_number, field_name="chunk_sequence_number")


@dataclass(frozen=True, kw_only=True)
class FactRole:
    """One ordered participant role of a fact."""

    role: str
    entity_id: str


@dataclass(frozen=True, kw_only=True)
class EvidenceEntry:
    """Authorized chunk-level citation backing a fact."""

    document_id: str
    chunk_sequence_number: int
    quote: str
    quote_start: int | None
    quote_end: int | None
    source_refs: tuple[str, ...]
    pages: tuple[int, ...] | None
    source_text: str
    document_name: str | None
    document_location: str | None

    def __post_init__(self) -> None:
        _require_non_negative_int(value=self.chunk_sequence_number, field_name="chunk_sequence_number")
        if self.pages is not None:
            if not self.pages:
                raise ValueError("pages must be nonempty or None")
            for page in self.pages:
                if isinstance(page, bool) or not isinstance(page, int):
                    raise ValueError("pages entries must be integers (not booleans)")
            if len(set(self.pages)) != len(self.pages):
                raise ValueError("pages must not contain duplicates")


@dataclass(frozen=True, kw_only=True)
class GraphFact:
    """Accepted fact with the fields of the public ``graph_evidence`` shape.

    ``source_revision`` is internal: it names the document revision the fact was read from and is never returned.
    """

    graph_id: str
    fact_id: str
    document_id: str
    source_revision: str
    statement: str
    predicate: str
    roles: tuple[FactRole, ...]
    attributes_json: str
    anchor_kind: AnchorKind
    anchor_id: str
    sources: tuple[ExtractionSource, ...]
    evidence: tuple[EvidenceEntry, ...]

    def __post_init__(self) -> None:
        if self.anchor_kind not in ANCHOR_KINDS:
            raise ValueError(f"anchor_kind must be one of {ANCHOR_KINDS}")
        for source in self.sources:
            if source not in EXTRACTION_SOURCES:
                raise ValueError(f"source must be one of {EXTRACTION_SOURCES}")
        if not self.evidence:
            raise ValueError("evidence must be nonempty")


@dataclass(frozen=True, kw_only=True)
class EntityAlias:
    """Visible source-scoped alias reference from stored alias rows."""

    short_name: str
    full_name: str
    document_id: str
    chunk_sequence_number: int
    quote: str
    quote_start: int | None
    quote_end: int | None
    source_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_non_negative_int(value=self.chunk_sequence_number, field_name="chunk_sequence_number")


@dataclass(frozen=True, kw_only=True)
class EntitySourceRef:
    """Visible source-scoped mention reference from stored mention rows."""

    document_id: str
    chunk_sequence_number: int
    quote: str
    quote_start: int | None
    quote_end: int | None
    source_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_non_negative_int(value=self.chunk_sequence_number, field_name="chunk_sequence_number")


@dataclass(frozen=True, kw_only=True)
class EntityItem:
    """Visible entity candidate returned by ``find_entities``."""

    entity_id: str
    name: str
    entity_type: str | None
    matched_aliases: tuple[EntityAlias, ...] = ()
    sources: tuple[EntitySourceRef, ...] = ()


@dataclass(frozen=True, kw_only=True)
class PathStep:
    """One fact-role traversal step inside a ``PathItem``."""

    from_entity_id: str
    from_role: str
    fact: GraphFact
    to_role: str
    to_entity_id: str


@dataclass(frozen=True, kw_only=True)
class PathItem:
    """Bounded visible path of one or two distinct facts."""

    entity_ids: tuple[str, ...]
    steps: tuple[PathStep, ...]

    def __post_init__(self) -> None:
        if len(self.entity_ids) not in (2, 3):
            raise ValueError("entity_ids must contain 2 or 3 entity IDs")
        if len(set(self.entity_ids)) != len(self.entity_ids):
            raise ValueError("entity_ids must be distinct")
        if len(self.steps) not in (1, MAX_PATH_FACTS) or len(self.steps) != len(self.entity_ids) - 1:
            raise ValueError("steps must contain 1 fewer entry than entity_ids")
        for index, step in enumerate(self.steps):
            if step.from_entity_id != self.entity_ids[index] or step.to_entity_id != self.entity_ids[index + 1]:
                raise ValueError("consecutive path steps must connect matching entity_ids")
        fact_ids = [step.fact.fact_id for step in self.steps]
        if len(set(fact_ids)) != len(fact_ids):
            raise ValueError("path facts must be distinct")


@dataclass(frozen=True, kw_only=True)
class ChunkItem:
    """Visited chunk contributing at least one new fact or entity in ``get_chunk_context``."""

    document_id: str
    chunk_sequence_number: int
    seed: bool
    facts: tuple[GraphFact, ...]
    entity_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _require_nonempty_str(value=self.document_id, field_name="document_id")
        _require_non_negative_int(value=self.chunk_sequence_number, field_name="chunk_sequence_number")
        if not self.facts and not self.entity_ids:
            raise ValueError("chunk item must contribute at least one fact or entity ID")
        if len(self.facts) > MAX_CHUNK_CONTEXT_FACTS:
            raise ValueError(f"facts must contain at most {MAX_CHUNK_CONTEXT_FACTS} items")
        if len(self.entity_ids) > MAX_CHUNK_CONTEXT_ENTITIES:
            raise ValueError(f"entity_ids must contain at most {MAX_CHUNK_CONTEXT_ENTITIES} items")
        fact_ids = [fact.fact_id for fact in self.facts]
        if fact_ids != sorted(set(fact_ids)):
            raise ValueError("facts must be unique and sorted by ascending fact_id")
        if list(self.entity_ids) != sorted(set(self.entity_ids)):
            raise ValueError("entity_ids must be unique and sorted in ascending order")


@dataclass(frozen=True, kw_only=True)
class ReadEnvelope[T]:
    """Typed bounded read result paired with completeness flag and reason codes."""

    items: tuple[T, ...]
    incomplete: bool
    reasons: tuple[ReasonCode, ...] = ()

    def __post_init__(self) -> None:
        for reason in self.reasons:
            if reason not in REASON_CODES:
                raise ValueError(f"unknown reason code: {reason!r}")
        if self.incomplete != bool(self.reasons):
            raise ValueError("incomplete must be True if and only if reasons is nonempty")


def merge_reasons(*reason_groups: Iterable[ReasonCode]) -> tuple[ReasonCode, ...]:
    """Return deduplicated reason codes in first-occurrence order."""
    seen: dict[ReasonCode, None] = {}
    for group in reason_groups:
        for reason in group:
            if reason not in REASON_CODES:
                raise ValueError(f"unknown reason code: {reason!r}")
            seen.setdefault(reason, None)
    return tuple(seen)


def projected_entity_id(*, namespace: str, name_key: str, members: Iterable[LocalKey]) -> EntityId:
    """Derive a group's stable projected entity ID from its smallest ``(document_id, local_id)``."""
    first_member = min(members, default=None)
    if first_member is None:
        raise ValueError("members must be nonempty")
    return EntityId(canonical_entity_id(namespace=namespace, name_key=name_key, first_member=first_member))


def path_sort_key(*, path: PathItem) -> tuple[int, tuple[str, ...]]:
    """Order paths by step count, then ascending fact IDs."""
    return (len(path.steps), tuple(step.fact.fact_id for step in path.steps))


def group_visible_cliques(
    *,
    namespace: str,
    name_key: str,
    members: Iterable[LocalKey],
    direct_pairs: Iterable[tuple[LocalKey, LocalKey]],
) -> list[tuple[EntityId, tuple[LocalKey, ...]]]:
    """Group visible same-name mentions that form a complete clique under direct support.

    Within one ``name_key``, a connected component becomes a single group only when every
    pair of its members has a direct visible link; otherwise each member stays its own
    singleton group. Stored merged IDs are never consulted.
    """
    member_set = set(members)
    adjacency: dict[LocalKey, set[LocalKey]] = {member: set() for member in member_set}
    for first, second in direct_pairs:
        if first == second or first not in member_set or second not in member_set:
            continue
        adjacency[first].add(second)
        adjacency[second].add(first)

    visited: set[LocalKey] = set()
    groups: list[tuple[EntityId, tuple[LocalKey, ...]]] = []
    for start in sorted(member_set):
        if start in visited:
            continue
        component = _connected_component(start=start, adjacency=adjacency)
        visited.update(component)
        if _is_clique(component=component, adjacency=adjacency):
            ordered = tuple(sorted(component))
            groups.append((projected_entity_id(namespace=namespace, name_key=name_key, members=ordered), ordered))
            continue
        for member in sorted(component):
            groups.append((projected_entity_id(namespace=namespace, name_key=name_key, members=(member,)), (member,)))
    groups.sort(key=lambda item: item[1])
    return groups


def _connected_component(*, start: LocalKey, adjacency: dict[LocalKey, set[LocalKey]]) -> set[LocalKey]:
    component: set[LocalKey] = {start}
    queue: deque[LocalKey] = deque([start])
    while queue:
        current = queue.popleft()
        for neighbor in adjacency[current]:
            if neighbor not in component:
                component.add(neighbor)
                queue.append(neighbor)
    return component


def _is_clique(*, component: set[LocalKey], adjacency: dict[LocalKey, set[LocalKey]]) -> bool:
    needed = len(component) - 1
    return all(len(adjacency[member] & component) == needed for member in component)
