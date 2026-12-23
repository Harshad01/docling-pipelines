# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Runs one graph tool call against the current scope and turns the read into citation-ready items."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_TOOL_RESULT_CHARS,
    CallDeadline,
    ChunkItem,
    EntityItem,
    GraphCallName,
    GraphFact,
    GraphId,
    GraphToolName,
    PathItem,
    ReadEnvelope,
    ReadScope,
    ReasonCode,
    RecordBudget,
    merge_reasons,
)
from docpipe.core.retrieval.agent.tool_graph import GraphToolError, GraphToolTarget, build_graph_tools
from docpipe.core.retrieval.application.evidence_assembly import (
    EvidenceAssemblyService,
    graph_fact_to_public_dict,
    path_item_to_public_dict,
)
from docpipe.core.retrieval.application.graph_current_targets import CurrentTargets
from docpipe.core.retrieval.application.graph_handles import GraphHandleTable
from docpipe.core.retrieval.application.graph_ledger import ChunkReference, EntityLookup, GraphCall, GraphLedger
from docpipe.core.retrieval.application.graph_payloads import (
    chunk_item_to_dict,
    entity_item_to_dict,
    fit_whole_items,
    found_fact_to_dict,
)
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_UNKNOWN_GRAPH = "unknown_graph"
_SEARCH_FACTS: GraphCallName = "search_facts"
_DEADLINE: ReasonCode = "deadline"
_OUTPUT_LIMIT: ReasonCode = "output_limit"
_UNAVAILABLE: ReasonCode = "unavailable"


@dataclass(frozen=True, kw_only=True)
class GraphCallResult:
    """What the model gets back. ``error`` is a fixed code and means the call never reached a store."""

    items: tuple[dict[str, Any], ...] = ()
    reasons: tuple[ReasonCode, ...] = ()
    error: str | None = None


@dataclass(frozen=True, kw_only=True)
class _Read:
    """A finished read after evidence assembly: the items, the facts and chunks they rest on and the reasons."""

    items: tuple[dict[str, Any], ...]
    facts: tuple[GraphFact, ...] = ()
    chunks: tuple[ChunkItem, ...] = ()
    reasons: tuple[ReasonCode, ...] = ()
    lookup: EntityLookup | None = None


class GraphCallExecutor:
    """Validates a call, revalidates the library, reads one store and assembles the evidence.

    Every call re-reads library membership, source revisions and ACLs through ``CurrentTargets``, so a
    revoked caller or a removed set is refused on the next call. A handle this run did not issue gets
    the generic refusal and leaves no trace in the ledger.
    """

    def __init__(
        self,
        *,
        handles: GraphHandleTable,
        resolver: GraphTargetResolver,
        verifier: ChunkBindingVerifier,
        assembly: EvidenceAssemblyService,
        ledger: GraphLedger,
        library_id: str,
        caller: str,
    ) -> None:
        self._handles = handles
        self._resolver = resolver
        self._verifier = verifier
        self._assembly = assembly
        self._ledger = ledger
        self._library_id = library_id
        self._caller = caller

    @staticmethod
    def tool_schemas() -> dict[str, dict[str, Any]]:
        """The generated argument schema of each graph tool, as the model gets it."""
        bundle = build_graph_tools(
            target_resolver=lambda graph_id: None, deadline=CallDeadline.start(), budget=RecordBudget()
        )
        return {
            name: {key: value for key, value in schema.items() if key != "title"}
            for name, schema in bundle.schemas.items()
        }

    def execute(
        self, *, tool: GraphToolName, raw_arguments: Mapping[str, Any], deadline: CallDeadline
    ) -> GraphCallResult:
        """Run one call. The deadline bounds the revalidation, the read and the evidence assembly."""
        current = self._current_targets(deadline=deadline)

        def target_for(graph_id: str) -> GraphToolTarget | None:
            """The reader, scope and verifier of a handle as the library is now; None when the target is gone."""
            target = current.get(graph_id=graph_id)
            if target is None:
                return None
            return GraphToolTarget(graph_port=target.reader, scope=target.scope, verifier=self._verifier)

        bundle = build_graph_tools(target_resolver=target_for, deadline=deadline, budget=RecordBudget())
        graph_id = raw_arguments.get("graph_id")
        try:
            outcome = bundle.dispatch(tool_name=tool, arguments=raw_arguments)
        except Exception as exc:
            # Resolving the target is the one step the tool layer does not guard.
            logger.warning("Graph tool %s could not resolve its target: %s", tool, type(exc).__name__)
            return self._refused(error=None, tool=tool, graph_id=graph_id)
        if isinstance(outcome, GraphToolError):
            return self._refused(error=outcome, tool=tool, graph_id=graph_id)
        target = current.get(graph_id=str(graph_id))
        if target is None:
            return self._refused(error=None, tool=tool, graph_id=graph_id)
        read = self._assemble(tool=tool, envelope=outcome, scope=target.scope, deadline=deadline)
        if tool == "find_entities":
            lookup = EntityLookup(
                graph_id=str(graph_id),
                name=raw_arguments["name"],
                entity_type=raw_arguments.get("entity_type"),
                items=outcome.items[: len(read.items)],
            )
            read = replace(read, lookup=lookup)
        reasons = merge_reasons(outcome.reasons, read.reasons)
        self._ledger.record(
            call=GraphCall(graph_id=str(graph_id), tool=tool, reasons=reasons),
            facts=read.facts,
            chunks=tuple(
                ChunkReference(
                    graph_id=str(graph_id),
                    document_id=chunk.document_id,
                    chunk_sequence_number=chunk.chunk_sequence_number,
                    entity_ids=chunk.entity_ids,
                )
                for chunk in read.chunks
            ),
            lookup=read.lookup,
        )
        return GraphCallResult(items=read.items, reasons=reasons)

    def search_facts(self, *, query: str, document_id: str | None, deadline: CallDeadline) -> list[GraphCallResult]:
        """Find facts by words in every graph of the run. The caller has validated the arguments."""
        # The library is resolved once for all graphs.
        targets = self._current_targets(deadline=deadline)
        return [
            self._search_graph(
                targets=targets, graph_id=graph_id, query=query, document_id=document_id, deadline=deadline
            )
            for graph_id in self._handles.graph_ids()
        ]

    def _search_graph(
        self, *, targets: CurrentTargets, graph_id: str, query: str, document_id: str | None, deadline: CallDeadline
    ) -> GraphCallResult:
        """Search one graph and record the call; a failure becomes a reason."""
        try:
            target = targets.get(graph_id=graph_id)
            if target is None:
                return self._refused(error=None, tool=_SEARCH_FACTS, graph_id=graph_id)
            found = target.reader.search_facts(
                graph_id=GraphId(graph_id),
                scope=target.scope,
                query=query,
                document_id=document_id,
                verifier=self._verifier,
                deadline=deadline,
                budget=RecordBudget(),
            )
            assembled = self._assembly.assemble_facts(
                facts=found.items, scope=target.scope, deadline=deadline, max_chars=None
            )
        except Exception as exc:
            logger.warning("A fact search failed: %s", type(exc).__name__)
            reason = _DEADLINE if deadline.expired() else _UNAVAILABLE
            self._ledger.record(call=GraphCall(graph_id=graph_id, tool=_SEARCH_FACTS, reasons=(reason,)))
            return GraphCallResult(reasons=(reason,))
        facts = tuple(item.fact for item in assembled.facts)
        reasons = merge_reasons(found.reasons, assembled.reasons)
        self._ledger.record(call=GraphCall(graph_id=graph_id, tool=_SEARCH_FACTS, reasons=reasons), facts=facts)
        return GraphCallResult(items=tuple(found_fact_to_dict(fact=fact) for fact in facts), reasons=reasons)

    def _current_targets(self, *, deadline: CallDeadline) -> CurrentTargets:
        """The targets of this run as the library is now."""
        return CurrentTargets(
            handles=self._handles,
            resolver=self._resolver,
            library_id=self._library_id,
            caller=self._caller,
            deadline=deadline,
        )

    def _refused(self, *, error: GraphToolError | None, tool: GraphCallName, graph_id: object) -> GraphCallResult:
        """A call that read nothing.

        Bad arguments and a handle this run never issued get a fixed error code. A handle that was issued
        but whose target is gone (set removed, caller revoked) is a generic ``unavailable`` result and
        counts in the coverage.
        """
        issued = isinstance(graph_id, str) and self._handles.binding(graph_id=graph_id) is not None
        if issued and (error is None or error.error == _UNKNOWN_GRAPH):
            self._ledger.record(call=GraphCall(graph_id=str(graph_id), tool=tool, reasons=(_UNAVAILABLE,)))
            return GraphCallResult(reasons=(_UNAVAILABLE,))
        return GraphCallResult(error=error.error if error is not None else _UNKNOWN_GRAPH)

    def _assemble(
        self, *, tool: GraphToolName, envelope: ReadEnvelope[Any], scope: ReadScope, deadline: CallDeadline
    ) -> _Read:
        """Turn the raw read into public items, recovered facts and reasons for the called tool."""
        if tool == "find_entities":
            return self._entities(envelope=envelope)
        if tool == "find_path":
            return self._paths(paths=envelope.items, scope=scope, deadline=deadline)
        if tool == "get_chunk_context":
            return self._chunks(chunks=envelope.items, scope=scope, deadline=deadline)
        return self._facts(facts=envelope.items, scope=scope, deadline=deadline)

    def _entities(self, *, envelope: ReadEnvelope[EntityItem]) -> _Read:
        """Entity candidates, cut by whole items at the tool result cap."""
        payloads = [entity_item_to_dict(item=item) for item in envelope.items]
        kept, trimmed = fit_whole_items(items=payloads, max_chars=MAX_TOOL_RESULT_CHARS)
        return _Read(items=tuple(kept), reasons=(_OUTPUT_LIMIT,) if trimmed else ())

    def _facts(self, *, facts: tuple[GraphFact, ...], scope: ReadScope, deadline: CallDeadline) -> _Read:
        """Facts whose evidence was proved against an authorized source chunk."""
        assembled = self._assembly.assemble_facts(facts=facts, scope=scope, deadline=deadline)
        kept = tuple(item.fact for item in assembled.facts)
        return _Read(
            items=tuple(graph_fact_to_public_dict(fact=fact) for fact in kept), facts=kept, reasons=assembled.reasons
        )

    def _paths(self, *, paths: tuple[PathItem, ...], scope: ReadScope, deadline: CallDeadline) -> _Read:
        """Paths whose steps all kept their proved facts."""
        assembled = self._assembly.assemble_paths(paths=paths, scope=scope, deadline=deadline)
        return _Read(
            items=tuple(path_item_to_public_dict(path=path) for path in assembled.paths),
            facts=tuple(item.fact for item in assembled.facts),
            reasons=assembled.reasons,
        )

    def _chunks(self, *, chunks: tuple[ChunkItem, ...], scope: ReadScope, deadline: CallDeadline) -> _Read:
        """Recover the facts of every chunk item together; a chunk left with nothing to show is dropped."""
        assembled = self._assembly.assemble_facts(
            facts=[fact for chunk in chunks for fact in chunk.facts], scope=scope, deadline=deadline, max_chars=None
        )
        recovered = {(item.fact.graph_id, item.fact.fact_id): item.fact for item in assembled.facts}
        rebuilt = []
        for chunk in chunks:
            facts = tuple(
                recovered[(fact.graph_id, fact.fact_id)]
                for fact in chunk.facts
                if (fact.graph_id, fact.fact_id) in recovered
            )
            if facts or chunk.entity_ids:
                rebuilt.append(replace(chunk, facts=facts))
        kept, trimmed = fit_whole_items(
            items=[chunk_item_to_dict(item=chunk) for chunk in rebuilt], max_chars=MAX_TOOL_RESULT_CHARS
        )
        delivered = rebuilt[: len(kept)]
        return _Read(
            items=tuple(kept),
            facts=tuple(fact for chunk in delivered for fact in chunk.facts),
            chunks=tuple(delivered),
            reasons=merge_reasons(assembled.reasons, (_OUTPUT_LIMIT,) if trimmed else ()),
        )
