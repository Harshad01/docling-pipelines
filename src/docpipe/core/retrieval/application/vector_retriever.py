# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Runs one query against every vector store of a library that the caller may read."""

from collections.abc import Mapping
from dataclasses import dataclass

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReasonCode
from docpipe.core.retrieval.application.graph_connections import GraphConnectionMap
from docpipe.core.retrieval.application.query_embedder import QueryEmbedder
from docpipe.core.retrieval.application.vector_target_planner import VectorPlan, VectorTargetPlanner
from docpipe.core.retrieval.domain.agent_run import VectorResult
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist
from docpipe.core.retrieval.domain.vector_search import VectorSearchPort, VectorSearchTarget
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


@dataclass(frozen=True)
class VectorSearchOutcome:
    """Hits grouped by document set, with the reasons a search is not complete."""

    results: tuple[VectorResult, ...]
    reasons: tuple[ReasonCode, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def incomplete(self) -> bool:
        return bool(self.reasons)


@dataclass(frozen=True)
class SetDescription:
    """What a member document set says about itself, and whether a search can reach it."""

    document_set_id: str
    purpose: str | None
    summary: str | None
    language: str | None
    searchable: bool


@dataclass(frozen=True)
class LibraryDescription:
    """The member sets of a library with the fixed note codes of the stores a search skips."""

    sets: tuple[SetDescription, ...]
    notes: tuple[str, ...] = ()


class VectorRetriever:
    """Plans the stores of a library and searches them one after the other within a deadline.

    shortcut: stores are searched sequentially, upgrade to a bounded fan-out when a library holds more
    than a handful of stores.
    """

    def __init__(
        self,
        *,
        resolver: DerivativeResolverPort,
        connections: GraphConnectionMap,
        allowlist: EmbeddingAllowlist,
        embedder: QueryEmbedder,
        searchers: Mapping[str, VectorSearchPort],
    ) -> None:
        self._resolver = resolver
        self._connections = connections
        self._allowlist = allowlist
        self._embedder = embedder
        self._searchers = searchers

    def describe(self, *, library_id: str) -> LibraryDescription:
        """Describe the member sets of the library without naming any store, index or connection."""
        derivatives, plan = self._plan_library(library_id=library_id)
        searchable_sets = {target.set_id for target in plan.targets}
        sets = tuple(
            SetDescription(
                document_set_id=str(derivative.document_set_id),
                purpose=derivative.purpose,
                summary=derivative.summary,
                language=derivative.language,
                searchable=derivative.document_set_id in searchable_sets,
            )
            for derivative in derivatives
        )
        return LibraryDescription(sets=sets, notes=plan.notes)

    def search(
        self,
        *,
        library_id: str,
        query: str,
        limit: int,
        caller: str,
        deadline: CallDeadline,
        document_id: str | None = None,
    ) -> VectorSearchOutcome:
        """Search every planned store for ``limit`` hits each, of one document when ``document_id`` is given.

        A store that fails, or that the deadline leaves no time for, makes the outcome incomplete and
        contributes no hits. Hits of different stores are never merged, because their scores differ.
        """
        _, plan = self._plan_library(library_id=library_id)
        query_vectors: dict[tuple[str, str], list[float] | None] = {}
        results: list[VectorResult] = []
        reasons: set[ReasonCode] = {"unavailable"} if plan.incomplete else set()
        for target in plan.targets:
            if deadline.expired():
                reasons.add("deadline")
                break
            query_vector = self._query_vector(target=target, query=query, cache=query_vectors)
            if query_vector is None:
                reasons.add("unavailable")
                continue
            try:
                hits = self._searchers[target.provider].search(
                    target=target,
                    query_vector=query_vector,
                    limit=limit,
                    caller=caller,
                    timeout_seconds=deadline.remaining(),
                    query_text=query,
                    document_id=document_id,
                )
            except Exception as exc:
                # Only the type is logged: the message may carry a host, an index name or a credential.
                logger.warning("A vector store search failed: %s", type(exc).__name__)
                reasons.add("unavailable")
                continue
            if hits:
                results.append(VectorResult(document_set_id=target.set_id, hits=tuple(hits)))
        ordered = sorted(results, key=lambda result: max(hit.score for hit in result.hits), reverse=True)
        return VectorSearchOutcome(results=tuple(ordered), reasons=tuple(sorted(reasons)), notes=plan.notes)

    def _query_vector(
        self, *, target: VectorSearchTarget, query: str, cache: dict[tuple[str, str], list[float] | None]
    ) -> list[float] | None:
        """Embed the query once per model; None when the embedding failed, so its stores are unavailable."""
        key = (target.embedding_provider, target.embedding_model_id)
        if key not in cache:
            try:
                cache[key] = self._embedder.embed(
                    provider=target.embedding_provider, model_id=target.embedding_model_id, text=query
                )
            except Exception as exc:
                logger.warning("Embedding the search query failed: %s", type(exc).__name__)
                cache[key] = None
        return cache[key]

    def _plan_library(self, *, library_id: str) -> tuple[list[DocumentSetDerivative], VectorPlan]:
        """Resolve the library now, so a membership or ACL change shows up on the next call."""
        derivatives = self._resolver.list_for_library(library_id=library_id)
        plan = VectorTargetPlanner.plan(
            derivatives=derivatives, connections=self._connections, allowlist=self._allowlist, searchers=self._searchers
        )
        return derivatives, plan
