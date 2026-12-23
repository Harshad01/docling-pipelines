# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The graph arm of the agent: run-bound graph tools, evidence checks and the graph fields of the response."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import chain, zip_longest
from typing import Any

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceChunkReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    GRAPH_TOOL_NAMES,
    MAX_FACT_SEARCH_LIMIT,
    REASON_CODES,
    CallDeadline,
    GraphFact,
    GraphToolName,
    ReasonCode,
    merge_reasons,
)
from docpipe.core.retrieval.agent.agent_loop import ToolRecord
from docpipe.core.retrieval.agent.agent_tool import AgentTool, ToolOutcome, ToolRunner
from docpipe.core.retrieval.agent.extension import AgentExtension, ExtensionDelivery, ExtensionRun
from docpipe.core.retrieval.agent.graph_call_executor import GraphCallExecutor
from docpipe.core.retrieval.agent.graph_citations import (
    FACT_KEY,
    GraphCitations,
    delivered_chunk_pairs,
    delivered_fact_keys,
)
from docpipe.core.retrieval.agent.prompt_host import PromptHost
from docpipe.core.retrieval.application.chunk_binding import AttachmentChunkBinding
from docpipe.core.retrieval.application.evidence_assembly import EvidenceAssemblyService
from docpipe.core.retrieval.application.graph_delivery import build_graph_delivery
from docpipe.core.retrieval.application.graph_handles import GraphHandleTable
from docpipe.core.retrieval.application.graph_ledger import GraphLedger
from docpipe.core.retrieval.application.graph_revalidation import GraphRevalidator, Revalidated
from docpipe.core.retrieval.application.graph_target_initializer import (
    GraphInitialization,
    GraphReaderOpener,
    GraphTargetInitializer,
)
from docpipe.core.retrieval.application.graph_target_resolution import GraphTargetResolver
from docpipe.core.retrieval.application.source_recovery import SourceRecoveryService
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_DESCRIBE_LIBRARY = "describe_library"
_VECTOR_SEARCH = "vector_search"
_FACT_SHARE = 4  # Facts take at most one part in four of a search result.
_DEADLINE: ReasonCode = "deadline"
_OUTPUT_LIMIT: ReasonCode = "output_limit"
_SOURCE_UNAVAILABLE: ReasonCode = "source_unavailable"
_UNAVAILABLE: ReasonCode = "unavailable"
_SUMMARY_FACTS = 10
_TOOL_DESCRIPTIONS = {
    "find_entities": "Look up entities of a graph by name or alias. Returns entity_id values with their sources.",
    "expand_entity": "Return the accepted facts that involve one entity_id of a graph.",
    "find_path": "Find paths of at most two facts between two entity_id values of a graph.",
    "get_facts": "Return accepted facts of a graph, selected by fact_ids or by the document_id that owns them.",
    "get_chunk_context": "Read source chunks of a graph, with their facts and entity IDs and optional neighbours.",
}


class GraphExtension:
    """Builds the extension that adds the graph arm to the agent host."""

    @staticmethod
    def create(
        *,
        resolver: GraphTargetResolver,
        open_reader: GraphReaderOpener,
        source_reader: SourceChunkReadPort,
        reserved_principals: frozenset[str],
        max_evidence_chars: int,
        max_result_chars: int,
    ) -> AgentExtension:
        """Return the extension.

        ``max_evidence_chars`` caps the ``graph_evidence`` list of a response, ``max_result_chars`` one tool result.
        """
        initializer = GraphTargetInitializer(resolver=resolver, open_reader=open_reader)

        def start_run(request: AgentRunRequest, deadline: CallDeadline) -> ExtensionRun:
            """Initialize the graph targets of one request within ``deadline`` and build its run state."""
            initialization = GraphExtension._initialize(initializer=initializer, request=request, deadline=deadline)
            ledger = GraphLedger()
            verifier = AttachmentChunkBinding(
                caller=request.owner, reader=source_reader, reserved_principals=reserved_principals
            )
            assembly = EvidenceAssemblyService(
                recovery=SourceRecoveryService(
                    caller=request.owner, reader=source_reader, reserved_principals=reserved_principals
                )
            )
            return GraphRun(
                initialization=initialization,
                ledger=ledger,
                executor=GraphCallExecutor(
                    handles=initialization.handles,
                    resolver=resolver,
                    verifier=verifier,
                    assembly=assembly,
                    ledger=ledger,
                    library_id=request.document_library_id,
                    caller=request.owner,
                ),
                revalidator=GraphRevalidator(
                    handles=initialization.handles,
                    resolver=resolver,
                    verifier=verifier,
                    assembly=assembly,
                    library_id=request.document_library_id,
                    caller=request.owner,
                ),
                max_evidence_chars=max_evidence_chars,
                max_result_chars=max_result_chars,
            )

        return AgentExtension(start_run=start_run)

    @staticmethod
    def _initialize(
        *, initializer: GraphTargetInitializer, request: AgentRunRequest, deadline: CallDeadline
    ) -> GraphInitialization:
        """No graph handles when the library cannot be resolved in time; the run still gets its answer."""
        if deadline.expired():
            return GraphInitialization(handles=GraphHandleTable(), reasons=(_DEADLINE,))
        try:
            return initializer.initialize(
                library_id=request.document_library_id, caller=request.owner, deadline=deadline
            )
        except Exception as exc:
            logger.warning("Graph targets could not be initialized: %s", type(exc).__name__)
            return GraphInitialization(handles=GraphHandleTable(), reasons=(_UNAVAILABLE,))


class GraphRun(ExtensionRun):
    """The graph state of one request: handles, ledger and the checks of what was delivered."""

    def __init__(
        self,
        *,
        initialization: GraphInitialization,
        ledger: GraphLedger,
        executor: GraphCallExecutor,
        revalidator: GraphRevalidator,
        max_evidence_chars: int,
        max_result_chars: int,
    ) -> None:
        has_handles = bool(initialization.handles.graph_ids())
        super().__init__(prompt_fragment=PromptHost.graph_fragment() if has_handles else None)
        self._initialization = initialization
        self._ledger = ledger
        self._executor = executor
        self._revalidator = revalidator
        self._max_evidence_chars = max_evidence_chars
        self._max_result_chars = max_result_chars

    def tools(self, *, baseline: Sequence[AgentTool]) -> Sequence[AgentTool]:
        """Let ``describe_library`` list the handles. With a handle, add the graph tools and facts to the search."""
        tools = [self._describing(tool=tool) if tool.name == _DESCRIBE_LIBRARY else tool for tool in baseline]
        if self._initialization.handles.graph_ids():
            tools = [self._with_facts(tool=tool) if tool.name == _VECTOR_SEARCH else tool for tool in tools]
            schemas = GraphCallExecutor.tool_schemas()
            tools.extend(
                AgentTool(
                    name=name,
                    description=_TOOL_DESCRIPTIONS[name],
                    parameters=schemas[name],
                    run=self._runner(tool=name),
                )
                for name in GRAPH_TOOL_NAMES
            )
        return tools

    def before_synthesis(self, *, records: Sequence[ToolRecord], deadline: CallDeadline) -> bool:
        """Do not ask for an answer over evidence that is no longer valid."""
        return not self._revalidate(records=records, deadline=deadline).has_losses

    def finish(
        self, *, answer: str | None, records: Sequence[ToolRecord], incomplete: bool, deadline: CallDeadline
    ) -> ExtensionDelivery:
        """Revalidate once more, then build the graph fields and replace an answer whose evidence was lost."""
        self._ledger.close()
        checked = self._revalidate(records=records, deadline=deadline)
        graph_records = [record for record in records if record.tool in GRAPH_TOOL_NAMES]
        loop_reasons = merge_reasons(*(self._reasons(record=record) for record in graph_records))
        loss_reasons = checked.reasons or (_SOURCE_UNAVAILABLE,)
        built = build_graph_delivery(
            initialization_reasons=self._initialization.reasons,
            calls=self._ledger.calls(),
            facts=list(checked.surviving.values()),
            delivery_reasons=merge_reasons(loop_reasons, loss_reasons if checked.has_losses else ()),
            max_chars=self._max_evidence_chars,
        )
        citations = GraphCitations.from_revalidated(checked=checked)
        return ExtensionDelivery(
            answer=self._summary(facts=built.facts) if checked.has_losses else answer,
            incomplete=incomplete or built.coverage["incomplete"],
            citable_document_ids=frozenset(citations.document_ids),
            citable_chunks=frozenset(citations.chunks),
            graph_evidence=list(built.evidence),
            graph_coverage=built.coverage,
        )

    def close(self) -> None:
        """Stop accepting calls and close every open reader."""
        self._ledger.close()
        self._initialization.handles.close()

    def _describing(self, *, tool: AgentTool) -> AgentTool:
        """``describe_library`` after one line per graph handle, and the reasons some targets have none."""
        graph_items = [
            {"graph_id": graph_id, "graph": "available", "document_set_ids": list(binding.member_set_ids)}
            for graph_id, binding in self._initialization.handles.issued()
        ]
        initialization = self._initialization

        def run(*, raw_arguments: Any, deadline: CallDeadline) -> ToolOutcome:
            """Run the tool and convert its result for the loop."""
            outcome = tool.run(raw_arguments=raw_arguments, deadline=deadline)
            if outcome.error is not None:
                return outcome
            return ToolOutcome(
                # First, because a long result is cut from its end and no graph tool works without a handle.
                items=[*graph_items, *outcome.items],
                incomplete=outcome.incomplete or initialization.incomplete,
                reasons=merge_reasons(outcome.reasons, initialization.reasons),
                notes=(*outcome.notes, *initialization.notes),
            )

        return AgentTool(name=tool.name, description=tool.description, parameters=tool.parameters, run=run)

    def _with_facts(self, *, tool: AgentTool) -> AgentTool:
        """``vector_search`` followed by the graph facts that match its query."""

        def run(*, raw_arguments: Mapping[str, Any], deadline: CallDeadline) -> ToolOutcome:
            """Search the passages, then the facts. The tool has validated the arguments when it returns no error."""
            passages = tool.run(raw_arguments=raw_arguments, deadline=deadline)
            if passages.error is not None:
                return passages
            facts, reasons = self._matching_facts(
                query=raw_arguments["query"],
                document_id=raw_arguments.get("document_id"),
                # A slow graph must not cost the passages, which are lost when the call passes its deadline.
                deadline=CallDeadline.start(remaining_seconds=deadline.remaining() / 2),
            )
            found = replace(
                passages,
                incomplete=passages.incomplete or bool(reasons),
                reasons=merge_reasons(passages.reasons, reasons),
            )
            return self._fit_search(passages=found, facts=facts)

        return AgentTool(
            name=tool.name,
            description=f"{tool.description} After the passages come a few facts of the graphs that match the words "
            "of the query, each with its quote.",
            parameters=tool.parameters,
            run=run,
        )

    def _matching_facts(
        self, *, query: str, document_id: str | None, deadline: CallDeadline
    ) -> tuple[list[dict[str, Any]], tuple[ReasonCode, ...]]:
        """The best facts of every graph, taken in turn, because the ranks of two graphs cannot be compared."""
        results = [
            self._executor.search_facts(graph_id=graph_id, query=query, document_id=document_id, deadline=deadline)
            for graph_id in self._initialization.handles.graph_ids()
        ]
        in_turn = chain.from_iterable(zip_longest(*(result.items for result in results)))
        facts = [{FACT_KEY: fact} for fact in in_turn if fact is not None]
        return facts[:MAX_FACT_SEARCH_LIMIT], merge_reasons(*(result.reasons for result in results))

    def _fit_search(self, *, passages: ToolOutcome, facts: list[dict[str, Any]]) -> ToolOutcome:
        """Give the facts their share of the result and the passages all the rest."""
        kept: list[dict[str, Any]] = []
        for fact in facts:
            if len(json.dumps([*kept, fact])) <= self._max_result_chars // _FACT_SHARE:
                kept.append(fact)
        result = replace(passages, items=[*passages.items, *kept])
        remaining = list(passages.items)
        while remaining and len(result.to_json()) > self._max_result_chars:
            remaining.pop()
            result = replace(
                passages,
                items=[*remaining, *kept],
                incomplete=True,
                reasons=merge_reasons(passages.reasons, (_OUTPUT_LIMIT,)),
            )
        return result

    def _runner(self, *, tool: GraphToolName) -> ToolRunner:
        """A tool runner that sends the call through the executor."""
        executor = self._executor

        def run(*, raw_arguments: Any, deadline: CallDeadline) -> ToolOutcome:
            result = executor.execute(tool=tool, raw_arguments=raw_arguments, deadline=deadline)
            if result.error is not None:
                return ToolOutcome.failed(error=result.error)
            return ToolOutcome(items=result.items, incomplete=bool(result.reasons), reasons=result.reasons)

        return run

    def _revalidate(self, *, records: Sequence[ToolRecord], deadline: CallDeadline) -> Revalidated:
        """Check the facts, entity lookups and chunks the model was shown against the library as it is now."""
        known = self._ledger.facts()
        keys = delivered_fact_keys(records=records)
        delivered_chunks = delivered_chunk_pairs(records=records)
        checked = self._revalidator.revalidate(
            facts={key: known[key] for key in keys if key in known},
            lookups=self._ledger.lookups(),
            chunks=[
                chunk
                for chunk in self._ledger.chunks()
                if (chunk.document_id, chunk.chunk_sequence_number) in delivered_chunks
            ],
            deadline=deadline,
        )
        unknown = {key for key in keys if key not in known}
        return replace(checked, lost=checked.lost | unknown) if unknown else checked

    @staticmethod
    def _reasons(*, record: ToolRecord) -> tuple[ReasonCode, ...]:
        """The reason codes of a record, in the fixed contract order."""
        return tuple(reason for reason in REASON_CODES if reason in record.reasons)

    @staticmethod
    def _summary(*, facts: list[GraphFact]) -> str:
        """Fixed wording plus the statements that still hold, so the text never depends on the lost evidence."""
        lines = [
            "Some graph evidence behind this answer is no longer available, so no generated answer is given.",
        ]
        if not facts:
            lines.append("No graph fact remains verified.")
            return "\n".join(lines)
        lines.append("Facts that remain verified:")
        lines.extend(f"- {fact.statement} [doc:{fact.evidence[0].document_id}]" for fact in facts[:_SUMMARY_FACTS])
        return "\n".join(lines)
