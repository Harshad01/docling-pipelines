# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Publishes or removes one document in a graph namespace as a single atomic unit."""

import json
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from types import TracebackType
from typing import Any

from docpipe.core.operators.graph.application.context_scoring import ContextScorer
from docpipe.core.operators.graph.application.rows_builder import add_semantic_rows, build_lexical_rows, to_json
from docpipe.core.operators.graph.domain.identity import (
    Assignment,
    LocalKey,
    assign_name_group,
    normalize_name,
    pair_key,
)
from docpipe.core.operators.graph.domain.models import (
    ALIAS_CONFLICT,
    DECISION_AMBIGUOUS,
    DECISION_MERGED,
    DISPOSITION_ACCEPTED,
    DocumentRows,
    PublishCounts,
    SourceDocument,
    StageTimers,
)
from docpipe.core.operators.graph.domain.ports.graph_store import GraphStorePort, GraphTransaction


class _StageTimer:
    """Tracks disjoint lexical, resolution and persistence durations on `StageTimers`."""

    def __init__(self, *, timers: StageTimers) -> None:
        self._timers = timers
        self._started = 0.0
        self._stages = 0.0

    def __enter__(self) -> "_StageTimer":
        self._started = time.perf_counter()
        self._stages = 0.0
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self._timers.persistence_seconds += time.perf_counter() - self._started - self._stages

    @contextmanager
    def stage(self, *, name: str) -> Iterator[None]:
        """Add this block's duration to `name` and exclude it from persistence time."""
        started = time.perf_counter()
        try:
            yield
        finally:
            elapsed = time.perf_counter() - started
            self._stages += elapsed
            setattr(self._timers, name, getattr(self._timers, name) + elapsed)


class DocumentPublisher:
    """Replaces or deletes whole documents.

    Everything a document changes, including the entity assignment of other documents that share a
    name with it, is written in one transaction, so a failure leaves the previous revision in place.
    """

    def __init__(self, *, store: GraphStorePort, scorer: ContextScorer) -> None:
        self._store = store
        self._scorer = scorer

    def publish(self, *, document: SourceDocument, timers: StageTimers) -> PublishCounts:
        """Replace the stored revision of a document with `document`.

        The counts describe what was committed. The timers also include the time of a failed attempt.
        """
        with _StageTimer(timers=timers) as timer, self._store.document_transaction() as transaction:
            names = sorted({normalize_name(entity.name) for entity in document.entities})
            existing_ids = (
                {row["canonical_id"] for row in transaction.entities_named(name_keys=names)} if names else set()
            )
            old_name_keys = transaction.delete_document(document_id=document.document_id)

            with timer.stage(name="lexical_seconds"):
                rows = build_lexical_rows(document=document)
            with timer.stage(name="resolution_seconds"):
                assignments, new_pairs, updates = self._resolve(
                    transaction=transaction, document=document, old_name_keys=old_name_keys or []
                )

            rows.support = new_pairs
            add_semantic_rows(rows=rows, document=document, assignments=assignments)
            transaction.write_document(rows=rows, updates=updates)
        return self._count_committed(rows=rows, replaced=old_name_keys is not None, existing_ids=existing_ids)

    def delete(self, *, document_id: str) -> bool:
        """Remove a document. Returns False when it was not stored."""
        with self._store.document_transaction() as transaction:
            name_keys = transaction.delete_document(document_id=document_id)
            if name_keys is None:
                return False
            stored, stored_pairs = self._load_groups(transaction=transaction, name_keys=name_keys)
            _, updates = self._reassign(name_keys=name_keys, stored=stored, pairs=stored_pairs, arriving={})
            transaction.update_resolution(updates=updates)
        return True

    def _resolve(
        self, *, transaction: GraphTransaction, document: SourceDocument, old_name_keys: list[str]
    ) -> tuple[dict[str, Assignment], list[dict[str, Any]], list[dict[str, Any]]]:
        """Score the arriving entities and derive the assignments of every affected name group."""
        arriving: dict[str, list[LocalKey]] = defaultdict(list)
        for entity in document.entities:
            arriving[normalize_name(entity.name)].append((document.document_id, entity.entity_id))
        name_keys = sorted(set(old_name_keys) | set(arriving))
        stored, stored_pairs = self._load_groups(transaction=transaction, name_keys=name_keys)
        new_pairs = self._scorer.qualifying_pairs(
            document_id=document.document_id,
            revision=document.source_revision,
            arriving=document.entities,
            stored=stored,
        )
        assignments, updates = self._reassign(
            name_keys=name_keys, stored=stored, pairs=[*stored_pairs, *new_pairs], arriving=arriving
        )
        own = {key[1]: assignment for key, assignment in assignments.items() if key[0] == document.document_id}
        return own, new_pairs, updates

    @staticmethod
    def _load_groups(
        *, transaction: GraphTransaction, name_keys: list[str]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Load the stored entities and pairs of the given name keys."""
        if not name_keys:
            return [], []
        return transaction.entities_named(name_keys=name_keys), transaction.support_pairs(name_keys=name_keys)

    def _reassign(
        self,
        *,
        name_keys: list[str],
        stored: list[dict[str, Any]],
        pairs: list[dict[str, Any]],
        arriving: dict[str, list[LocalKey]],
    ) -> tuple[dict[LocalKey, Assignment], list[dict[str, Any]]]:
        """Derive the assignments of every affected name group again and list the stored ones that changed."""
        stored_by_key = {(row["document_id"], row["local_id"]): row for row in stored}
        stored_members: dict[str, list[LocalKey]] = defaultdict(list)
        for key, row in stored_by_key.items():
            stored_members[row["name_key"]].append(key)
        scores = {
            pair_key(first=(row["document_a"], row["local_a"]), second=(row["document_b"], row["local_b"])): row[
                "score"
            ]
            for row in pairs
        }
        assignments: dict[LocalKey, Assignment] = {}
        for name_key in name_keys:
            assignments |= assign_name_group(
                namespace=self._store.namespace,
                name_key=name_key,
                members=[*stored_members[name_key], *arriving.get(name_key, [])],
                qualifying_pairs=scores,
            )
        updates = [
            {
                "document_id": key[0],
                "local_id": key[1],
                "canonical_id": assignment.entity_id,
                "decision": assignment.decision,
                "candidates_json": to_json([list(candidate) for candidate in assignment.candidates]),
            }
            for key, assignment in assignments.items()
            if key in stored_by_key and self._changed(row=stored_by_key[key], assignment=assignment)
        ]
        return assignments, updates

    @staticmethod
    def _changed(*, row: dict[str, Any], assignment: Assignment) -> bool:
        """Tell whether a stored assignment differs from the computed one."""
        stored_candidates = [tuple(candidate) for candidate in json.loads(row["candidates_json"])]
        return (row["canonical_id"], row["decision"], stored_candidates) != (
            assignment.entity_id,
            assignment.decision,
            list(assignment.candidates),
        )

    @staticmethod
    def _count_committed(*, rows: DocumentRows, replaced: bool, existing_ids: set[str]) -> PublishCounts:
        """Count what a committed document wrote."""
        decisions = [row["decision"] for row in rows.local_entities]
        merged = decisions.count(DECISION_MERGED)
        return PublishCounts(
            replaced=replaced,
            chunks=len(rows.chunks),
            sections=len(rows.sections),
            entities_created=len({row["canonical_id"] for row in rows.local_entities} - existing_ids),
            entities_merged=merged,
            facts=len(rows.facts),
            flagged_facts=sum(row["disposition"] != DISPOSITION_ACCEPTED for row in rows.facts),
            alias_conflicts=len(
                {normalize_name(row["short_name"]) for row in rows.aliases if row["status"] == ALIAS_CONFLICT}
            ),
            resolution_ambiguities=decisions.count(DECISION_AMBIGUOUS),
        )
