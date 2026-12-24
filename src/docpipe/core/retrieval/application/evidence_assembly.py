# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Bounded citation-ready evidence assembly over recovered graph facts and paths."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from typing import Any

from docpipe.core.operators.graph.domain.models import CONTENT_REVISION_PREFIX
from docpipe.core.operators.graph.domain.ports.graph_read import GraphChunk
from docpipe.core.operators.graph.domain.projection import SetGrant
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_TOOL_RESULT_CHARS,
    CallDeadline,
    ChunkRef,
    EvidenceEntry,
    GraphFact,
    PathItem,
    PathStep,
    ReadScope,
    ReasonCode,
    SourceGrant,
    merge_reasons,
)
from docpipe.core.retrieval.application.source_recovery import RecoveredChunk, SourceRecoveryService
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

type _ChunksBySet = Mapping[str, Mapping[ChunkRef, RecoveredChunk]]

_ENVELOPE_KEYS = frozenset({"literals", "time", "diagnostics"})
_DIAGNOSTIC_ARRAY_KEYS = ("rejected_roles", "value_checks", "conflicting_proposals")
_SOURCE_UNAVAILABLE: ReasonCode = "source_unavailable"
_OUTPUT_LIMIT: ReasonCode = "output_limit"
_DEADLINE: ReasonCode = "deadline"


@dataclass(frozen=True, kw_only=True)
class ProjectionSupport:
    """Caller-supplied support chunks and facts backing one projected entity ID."""

    support_chunks: tuple[ChunkRef, ...] = ()
    support_fact_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class AssembledEvidence:
    """One recovered citation entry paired with the grants that proved it."""

    entry: EvidenceEntry
    grants: tuple[SourceGrant, ...]
    original_index: int


@dataclass(frozen=True, kw_only=True)
class AssembledFact:
    """Citation-ready fact with its proving grants and projection-support dependencies."""

    fact: GraphFact
    evidence: tuple[AssembledEvidence, ...]
    support_chunks: tuple[ChunkRef, ...] = ()
    support_fact_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class AssembledFactsResult:
    """Bounded citation-ready facts, omitted keys, lost support, and completeness reasons."""

    facts: tuple[AssembledFact, ...]
    omitted_fact_keys: tuple[tuple[str, str], ...]
    lost_entity_ids: tuple[str, ...]
    incomplete: bool
    reasons: tuple[ReasonCode, ...]


@dataclass(frozen=True, kw_only=True)
class AssembledPathsResult:
    """Bounded citation-ready paths paired with surviving facts and completeness reasons."""

    paths: tuple[PathItem, ...]
    facts: tuple[AssembledFact, ...]
    omitted_fact_keys: tuple[tuple[str, str], ...]
    lost_entity_ids: tuple[str, ...]
    incomplete: bool
    reasons: tuple[ReasonCode, ...]


def evidence_entry_to_public_dict(*, entry: EvidenceEntry) -> dict[str, Any]:
    """Serialize one ``EvidenceEntry`` to the exact public ``graph_evidence[].evidence[]`` shape."""
    return {
        "document_id": entry.document_id,
        "chunk_sequence_number": entry.chunk_sequence_number,
        "quote": entry.quote,
        "quote_start": entry.quote_start,
        "quote_end": entry.quote_end,
        "source_refs": list(entry.source_refs),
        "pages": None if entry.pages is None else list(entry.pages),
        "source_text": entry.source_text,
        "document_name": entry.document_name,
        "document_location": entry.document_location,
    }


def graph_fact_to_public_dict(*, fact: GraphFact) -> dict[str, Any]:
    """Serialize one ``GraphFact`` to the exact public ``graph_evidence[]`` shape."""
    return {
        "graph_id": fact.graph_id,
        "fact_id": fact.fact_id,
        "document_id": fact.document_id,
        "statement": fact.statement,
        "predicate": fact.predicate,
        "roles": [{"role": role.role, "entity_id": role.entity_id} for role in fact.roles],
        "attributes_json": fact.attributes_json,
        "anchor_kind": fact.anchor_kind,
        "anchor_id": fact.anchor_id,
        "sources": list(fact.sources),
        "evidence": [evidence_entry_to_public_dict(entry=entry) for entry in fact.evidence],
    }


def path_item_to_public_dict(*, path: PathItem) -> dict[str, Any]:
    """Serialize one ``PathItem`` to the public path shape using ``graph_fact_to_public_dict``."""
    return {
        "entity_ids": list(path.entity_ids),
        "steps": [
            {
                "from_entity_id": step.from_entity_id,
                "from_role": step.from_role,
                "fact": graph_fact_to_public_dict(fact=step.fact),
                "to_role": step.to_role,
                "to_entity_id": step.to_entity_id,
            }
            for step in path.steps
        ],
    }


class EvidenceAssemblyService:
    """Recovers, validates, and trims graph facts and paths into citation-ready domain records.

    Original evidence ordering and index semantics are preserved. A fact is omitted whenever
    filtering would shift a surviving entry's index or leave an indexed value check without its
    source; paths depending on omitted facts or lost entity support are omitted alongside them.
    """

    def __init__(self, *, recovery: SourceRecoveryService) -> None:
        self._recovery = recovery

    def assemble_facts(
        self,
        *,
        facts: Sequence[GraphFact],
        scope: ReadScope,
        deadline: CallDeadline,
        max_chars: int | None = MAX_TOOL_RESULT_CHARS,
        entity_support: Mapping[str, ProjectionSupport] | None = None,
        unavailable_support_chunks: AbstractSet[ChunkRef] = frozenset(),
        unavailable_fact_ids: AbstractSet[str] = frozenset(),
    ) -> AssembledFactsResult:
        """Recover unique facts in input order, enforce index stability, and trim whole items."""
        self._validate_max_chars(max_chars=max_chars)
        unique_facts = self._dedupe_facts(facts=facts)
        reasons: list[ReasonCode] = []
        omitted_keys: list[tuple[str, str]] = []
        assembled: list[AssembledFact] = []
        support_map = entity_support or {}

        chunks_by_set = self._recover_chunks(facts=unique_facts, scope=scope, deadline=deadline)
        for fact in unique_facts:
            key = (fact.graph_id, fact.fact_id)
            recovered, fact_reasons = self._assemble_one_fact(
                fact=fact, scope=scope, chunks_by_set=chunks_by_set, deadline=deadline, support_map=support_map
            )
            reasons.extend(fact_reasons)
            if recovered is None:
                omitted_keys.append(key)
                continue
            assembled.append(recovered)

        assembled, newly_omitted_keys, lost_entities = self._prune_lost_support(
            assembled=assembled,
            omitted_keys=omitted_keys,
            support_map=support_map,
            unavailable_chunks=unavailable_support_chunks,
            unavailable_fact_ids=unavailable_fact_ids,
        )
        if newly_omitted_keys:
            omitted_keys.extend(newly_omitted_keys)
            reasons.append(_SOURCE_UNAVAILABLE)

        if max_chars is not None:
            assembled, trimmed_keys = self._trim_whole_items(
                items=assembled,
                max_chars=max_chars,
                to_payload=lambda item: graph_fact_to_public_dict(fact=item.fact),
                to_key=lambda item: (item.fact.graph_id, item.fact.fact_id),
            )
            if trimmed_keys:
                omitted_keys.extend(trimmed_keys)
                reasons.append(_OUTPUT_LIMIT)

        merged = merge_reasons(reasons)
        logger.debug(
            "Assembled %s facts (%s omitted, incomplete=%s)",
            len(assembled),
            len(omitted_keys),
            bool(merged),
        )
        return AssembledFactsResult(
            facts=tuple(assembled),
            omitted_fact_keys=tuple(omitted_keys),
            lost_entity_ids=tuple(sorted(lost_entities)),
            incomplete=bool(merged),
            reasons=merged,
        )

    def assemble_paths(
        self,
        *,
        paths: Sequence[PathItem],
        scope: ReadScope,
        deadline: CallDeadline,
        max_chars: int | None = MAX_TOOL_RESULT_CHARS,
        entity_support: Mapping[str, ProjectionSupport] | None = None,
        unavailable_support_chunks: AbstractSet[ChunkRef] = frozenset(),
        unavailable_fact_ids: AbstractSet[str] = frozenset(),
    ) -> AssembledPathsResult:
        """Recover facts backing each path, drop broken paths, and trim whole paths to ``max_chars``."""
        self._validate_max_chars(max_chars=max_chars)
        raw_facts = [step.fact for path in paths for step in path.steps]
        facts_result = self.assemble_facts(
            facts=raw_facts,
            scope=scope,
            deadline=deadline,
            max_chars=None,
            entity_support=entity_support,
            unavailable_support_chunks=unavailable_support_chunks,
            unavailable_fact_ids=unavailable_fact_ids,
        )
        assembled_by_key = {(item.fact.graph_id, item.fact.fact_id): item for item in facts_result.facts}
        lost_entities = set(facts_result.lost_entity_ids)
        reasons: list[ReasonCode] = list(facts_result.reasons)

        surviving_paths: list[PathItem] = []
        for path in paths:
            rebuilt = self._rebuild_path(path=path, assembled_by_key=assembled_by_key, lost_entities=lost_entities)
            if rebuilt is None:
                continue
            surviving_paths.append(rebuilt)

        if max_chars is not None:
            surviving_paths, trimmed_paths = self._trim_whole_items(
                items=surviving_paths,
                max_chars=max_chars,
                to_payload=lambda item: path_item_to_public_dict(path=item),
                to_key=lambda item: item,
            )
            if trimmed_paths:
                reasons.append(_OUTPUT_LIMIT)

        surviving_fact_keys = {
            (step.fact.graph_id, step.fact.fact_id) for path in surviving_paths for step in path.steps
        }
        surviving_facts = tuple(
            item for item in facts_result.facts if (item.fact.graph_id, item.fact.fact_id) in surviving_fact_keys
        )
        # Deduplicate input fact keys in discovery order so each omitted key is reported once.
        input_fact_keys = dict.fromkeys((fact.graph_id, fact.fact_id) for fact in raw_facts)
        omitted_keys = tuple(key for key in input_fact_keys if key not in surviving_fact_keys)
        merged = merge_reasons(reasons)
        logger.debug(
            "Assembled %s paths (%s facts, incomplete=%s)",
            len(surviving_paths),
            len(surviving_facts),
            bool(merged),
        )
        return AssembledPathsResult(
            paths=tuple(surviving_paths),
            facts=surviving_facts,
            omitted_fact_keys=omitted_keys,
            lost_entity_ids=tuple(sorted(lost_entities)),
            incomplete=bool(merged),
            reasons=merged,
        )

    def _recover_chunks(self, *, facts: Sequence[GraphFact], scope: ReadScope, deadline: CallDeadline) -> _ChunksBySet:
        """Read the evidence chunks of all facts together, one read per set. A set left out was not reached in time."""
        chunks_by_set: dict[str, Mapping[ChunkRef, RecoveredChunk]] = {}
        for grant in scope.active_grants:
            if deadline.expired():
                break
            wanted = [
                GraphChunk(
                    ref=ChunkRef(document_id=entry.document_id, chunk_sequence_number=entry.chunk_sequence_number),
                    source_revision=fact.source_revision,
                    text=entry.source_text,
                )
                for fact in facts
                for entry in fact.evidence
                if self._grants_revision(grant=grant, document_id=entry.document_id, revision=fact.source_revision)
            ]
            chunks_by_set[grant.set_id] = self._recovery.recover_chunks(grant=grant, chunks=wanted, deadline=deadline)
        return chunks_by_set

    def _assemble_one_fact(
        self,
        *,
        fact: GraphFact,
        scope: ReadScope,
        chunks_by_set: _ChunksBySet,
        deadline: CallDeadline,
        support_map: Mapping[str, ProjectionSupport],
    ) -> tuple[AssembledFact | None, list[ReasonCode]]:
        """Recover all evidence entries for one fact and omit it if any index would shift."""
        referenced_indices = self._extract_value_check_indices(
            attributes_json=fact.attributes_json,
            evidence_count=len(fact.evidence),
        )
        if referenced_indices is None:
            return None, [_SOURCE_UNAVAILABLE]

        recovered_entries: list[AssembledEvidence | None] = []
        fact_reasons: list[ReasonCode] = []
        for index, entry in enumerate(fact.evidence):
            assembled_entry, entry_reasons = self._recover_entry(
                entry=entry,
                original_index=index,
                source_revision=fact.source_revision,
                scope=scope,
                chunks_by_set=chunks_by_set,
                deadline=deadline,
            )
            fact_reasons.extend(entry_reasons)
            recovered_entries.append(assembled_entry)

        retained = [item for item in recovered_entries if item is not None]
        dropped_indices = [index for index, item in enumerate(recovered_entries) if item is None]
        if dropped_indices:
            if not retained:
                return None, fact_reasons or [_SOURCE_UNAVAILABLE]
            if any(index in referenced_indices for index in dropped_indices):
                return None, fact_reasons
            # Dropping an entry before a retained entry would shift the retained entry's index.
            if dropped_indices[0] < retained[-1].original_index:
                return None, fact_reasons

        updated_fact = replace(fact, evidence=tuple(item.entry for item in retained))
        support_chunks, support_fact_ids = self._collect_fact_support(fact=updated_fact, support_map=support_map)
        return (
            AssembledFact(
                fact=updated_fact,
                evidence=tuple(retained),
                support_chunks=support_chunks,
                support_fact_ids=support_fact_ids,
            ),
            fact_reasons,
        )

    def _recover_entry(
        self,
        *,
        entry: EvidenceEntry,
        original_index: int,
        source_revision: str,
        scope: ReadScope,
        chunks_by_set: _ChunksBySet,
        deadline: CallDeadline,
    ) -> tuple[AssembledEvidence | None, list[ReasonCode]]:
        """Check one entry against the chunk of every active grant for its revision."""
        chunk_ref = ChunkRef(document_id=entry.document_id, chunk_sequence_number=entry.chunk_sequence_number)
        proved = []
        hit_deadline = False
        for grant in scope.active_grants:
            if not self._grants_revision(grant=grant, document_id=entry.document_id, revision=source_revision):
                continue
            chunk = chunks_by_set.get(grant.set_id, {}).get(chunk_ref)
            if chunk is None:
                hit_deadline = hit_deadline or deadline.expired()
                continue
            # Another fact can ask for the same chunk with other text, so the proof is checked per entry.
            if chunk.text != entry.source_text:
                continue
            evidence = self._recovery.recover_evidence(
                chunk=chunk, quote=entry.quote, quote_start=entry.quote_start, quote_end=entry.quote_end
            )
            if evidence is not None:
                proved.append(evidence)

        reasons: list[ReasonCode] = []
        if hit_deadline:
            reasons.append(_DEADLINE)
        if not proved:
            if not hit_deadline:
                reasons.append(_SOURCE_UNAVAILABLE)
            return None, reasons

        # The first proving grant in scope order deterministically supplies pages, document_name, and location.
        first = proved[0]
        hydrated = replace(
            entry,
            pages=first.pages,
            source_text=first.source_text,
            document_name=first.document_name,
            document_location=first.document_location,
        )
        return (
            AssembledEvidence(
                entry=hydrated,
                grants=tuple(item.grant for item in proved),
                original_index=original_index,
            ),
            reasons,
        )

    @staticmethod
    def _validate_max_chars(*, max_chars: int | None) -> None:
        """Reject boolean or negative character caps."""
        if max_chars is None:
            return
        if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 0:
            raise ValueError("max_chars must be an integer >= 0 or None")

    @classmethod
    def _grants_revision(cls, *, grant: SetGrant, document_id: str, revision: str) -> bool:
        return grant.documents.get(document_id) == revision and cls._is_content_revision(revision=revision)

    @staticmethod
    def _is_content_revision(*, revision: str) -> bool:
        """Return True for a content revision with a nonempty suffix."""
        return revision.startswith(CONTENT_REVISION_PREFIX) and bool(revision[len(CONTENT_REVISION_PREFIX) :].strip())

    @staticmethod
    def _dedupe_facts(*, facts: Sequence[GraphFact]) -> list[GraphFact]:
        """Keep the first occurrence of each ``(graph_id, fact_id)`` pair."""
        seen: set[tuple[str, str]] = set()
        unique: list[GraphFact] = []
        for fact in facts:
            key = (fact.graph_id, fact.fact_id)
            if key in seen:
                continue
            seen.add(key)
            unique.append(fact)
        return unique

    @staticmethod
    def _extract_value_check_indices(*, attributes_json: str, evidence_count: int) -> frozenset[int] | None:
        """Validate the attribute envelope without modifying it and return ``diagnostics.value_checks`` indices."""
        try:
            envelope = json.loads(attributes_json)
        except (TypeError, ValueError):
            return None
        if not isinstance(envelope, dict) or set(envelope) != _ENVELOPE_KEYS:
            return None
        if not isinstance(envelope["literals"], dict):
            return None
        if envelope["time"] is not None and not isinstance(envelope["time"], str):
            return None
        diagnostics = envelope["diagnostics"]
        if not isinstance(diagnostics, dict):
            return None
        for key in _DIAGNOSTIC_ARRAY_KEYS:
            if not isinstance(diagnostics.get(key), list):
                return None

        # Literal keys with diagnostic-like names stay under literals and are never scanned here.
        indices: set[int] = set()
        for check in diagnostics["value_checks"]:
            if not isinstance(check, dict):
                return None
            if "evidence_index" not in check:
                continue
            value = check["evidence_index"]
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < evidence_count:
                return None
            indices.add(value)
        return frozenset(indices)

    @staticmethod
    def _fact_entity_ids(*, fact: GraphFact) -> set[str]:
        """Return role entity IDs plus the anchor ID when the fact is entity-anchored."""
        entities = {role.entity_id for role in fact.roles}
        if fact.anchor_kind == "entity":
            entities.add(fact.anchor_id)
        return entities

    @classmethod
    def _collect_fact_support(
        cls, *, fact: GraphFact, support_map: Mapping[str, ProjectionSupport]
    ) -> tuple[tuple[ChunkRef, ...], tuple[str, ...]]:
        """Gather unique support chunks and fact IDs for entities referenced by ``fact``."""
        chunks: dict[ChunkRef, None] = {}
        fact_ids: dict[str, None] = {}
        for entity_id in sorted(cls._fact_entity_ids(fact=fact)):
            support = support_map.get(entity_id)
            if support is None:
                continue
            for chunk in support.support_chunks:
                chunks.setdefault(chunk, None)
            for support_fact_id in support.support_fact_ids:
                fact_ids.setdefault(support_fact_id, None)
        return tuple(chunks), tuple(fact_ids)

    @classmethod
    def _prune_lost_support(
        cls,
        *,
        assembled: Sequence[AssembledFact],
        omitted_keys: Sequence[tuple[str, str]],
        support_map: Mapping[str, ProjectionSupport],
        unavailable_chunks: AbstractSet[ChunkRef],
        unavailable_fact_ids: AbstractSet[str],
    ) -> tuple[list[AssembledFact], list[tuple[str, str]], set[str]]:
        """Propagate lost entity support transitively across facts supported by omitted facts or chunks."""
        omitted_fact_ids = set(unavailable_fact_ids) | {fact_id for _, fact_id in omitted_keys}
        lost_entities: set[str] = set()

        while True:
            newly_lost = {
                entity_id
                for entity_id, support in support_map.items()
                if entity_id not in lost_entities
                and (
                    any(chunk in unavailable_chunks for chunk in support.support_chunks)
                    or any(fact_id in omitted_fact_ids for fact_id in support.support_fact_ids)
                )
            }
            if not newly_lost:
                break
            lost_entities.update(newly_lost)
            for item in assembled:
                if item.fact.fact_id not in omitted_fact_ids and cls._fact_entity_ids(fact=item.fact) & lost_entities:
                    omitted_fact_ids.add(item.fact.fact_id)

        surviving: list[AssembledFact] = []
        newly_omitted_keys: list[tuple[str, str]] = []
        for item in assembled:
            if cls._fact_entity_ids(fact=item.fact) & lost_entities:
                newly_omitted_keys.append((item.fact.graph_id, item.fact.fact_id))
            else:
                surviving.append(item)

        return surviving, newly_omitted_keys, lost_entities

    @staticmethod
    def _rebuild_path(
        *,
        path: PathItem,
        assembled_by_key: Mapping[tuple[str, str], AssembledFact],
        lost_entities: AbstractSet[str],
    ) -> PathItem | None:
        """Substitute recovered facts into ``path``, or return None if a step or entity was lost."""
        if any(entity_id in lost_entities for entity_id in path.entity_ids):
            return None
        steps: list[PathStep] = []
        for step in path.steps:
            recovered = assembled_by_key.get((step.fact.graph_id, step.fact.fact_id))
            if recovered is None:
                return None
            steps.append(replace(step, fact=recovered.fact))
        return PathItem(entity_ids=path.entity_ids, steps=tuple(steps))

    @staticmethod
    def _trim_whole_items[T, K](
        *,
        items: Sequence[T],
        max_chars: int,
        to_payload: Callable[[T], object],
        to_key: Callable[[T], K],
    ) -> tuple[list[T], list[K]]:
        """Keep the longest prefix of whole items whose compact JSON array fits in ``max_chars``."""
        kept: list[T] = []
        trimmed: list[K] = []
        total_chars = 2  # JSON array brackets.
        overflow = False
        for item in items:
            # Survivors keep their input order, so the first item that does not fit ends the list.
            if overflow:
                trimmed.append(to_key(item))
                continue
            serialized_len = len(json.dumps(to_payload(item), separators=(",", ":"), ensure_ascii=False))
            separator = 1 if kept else 0
            if total_chars + separator + serialized_len > max_chars:
                overflow = True
                trimmed.append(to_key(item))
                continue
            total_chars += separator + serialized_len
            kept.append(item)
        return kept, trimmed
