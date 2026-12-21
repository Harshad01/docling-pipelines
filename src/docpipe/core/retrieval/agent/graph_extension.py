# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The graph arm of the agent: run-bound graph tools, evidence checks and the graph fields of the response."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from docpipe.core.operators.graph.domain.ports.source_chunk_read import SourceChunkReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    GRAPH_TOOL_NAMES,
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
from docpipe.core.retrieval.agent.graph_citations import GraphCitations, delivered_fact_keys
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
    ) -> AgentExtension:
        """Return the extension. ``max_evidence_chars`` caps the ``graph_evidence`` list of a response."""
        initializer = GraphTargetInitializer(resolver=resolver, open_reader=open_reader)

        def start_run(request: AgentRunRequest) -> ExtensionRun:
            """Initialize the graph targets of one request and build its run state."""
            initialization = GraphExtension._initialize(initializer=initializer, request=request)
            ledger = GraphLedger()
            verifier = AttachmentChunkBinding(
                caller=request.owner, reader=source_reader, reserved_principals=reserved_principals
            )
            assembly = EvidenceAssemblyService(
                recovery=SourceRecoveryService(
                    caller=request.owner, reader=source_reader, reserved_principals=reserved_principals
                )
            )
            common: dict[str, Any] = {
                "handles": initialization.handles,
                "resolver": resolver,
                "verifier": verifier,
                "assembly": assembly,
                "library_id": request.document_library_id,
                "caller": request.owner,
            }
            return GraphRun(
                initialization=initialization,
                ledger=ledger,
                executor=GraphCallExecutor(ledger=ledger, **common),
                revalidator=GraphRevalidator(**common),
                max_evidence_chars=max_evidence_chars,
            )

        return AgentExtension(start_run=start_run)

    @staticmethod
    def _initialize(*, initializer: GraphTargetInitializer, request: AgentRunRequest) -> GraphInitialization:
        """A failure while resolving the library leaves the run without graph handles, never without an answer."""
        try:
            return initializer.initialize(
                library_id=request.document_library_id, caller=request.owner, deadline=CallDeadline.start()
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
    ) -> None:
        has_handles = bool(initialization.handles.graph_ids())
        super().__init__(prompt_fragment=PromptHost.graph_fragment() if has_handles else None)
        self._initialization = initialization
        self._ledger = ledger
        self._executor = executor
        self._revalidator = revalidator
        self._max_evidence_chars = max_evidence_chars

    def tools(self, *, baseline: Sequence[AgentTool]) -> Sequence[AgentTool]:
        """Add the five graph tools when a handle exists, and let ``describe_library`` list the handles."""
        tools = [self._describing(tool=tool) if tool.name == _DESCRIBE_LIBRARY else tool for tool in baseline]
        if self._initialization.handles.graph_ids():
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

    def before_synthesis(self, *, records: Sequence[ToolRecord]) -> bool:
        """Do not ask for an answer over evidence that is no longer valid."""
        return not self._revalidate(records=records)[1].has_losses

    def finish(self, *, answer: str | None, records: Sequence[ToolRecord], incomplete: bool) -> ExtensionDelivery:
        """Revalidate once more, then build the graph fields and replace an answer whose evidence was lost."""
        self._ledger.close()
        _, checked = self._revalidate(records=records)
        graph_records = [record for record in records if record.tool in GRAPH_TOOL_NAMES]
        loop_reasons = merge_reasons(*(self._reasons(record=record) for record in graph_records))
        delivery_reasons = merge_reasons(loop_reasons, (_SOURCE_UNAVAILABLE,) if checked.has_losses else ())
        built = build_graph_delivery(
            initialization_reasons=self._initialization.reasons,
            calls=self._ledger.calls(),
            facts=list(checked.surviving.values()),
            delivery_reasons=delivery_reasons,
            max_chars=self._max_evidence_chars,
        )
        citations = GraphCitations.collect(records=records)
        return ExtensionDelivery(
            answer=self._summary(facts=list(checked.surviving.values())) if checked.has_losses else answer,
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
        """``describe_library`` plus one line per graph handle and the reasons some targets have none."""
        handles = self._initialization.handles
        graph_items = [
            {"graph_id": graph_id, "graph": "available", "document_set_ids": list(binding.member_set_ids)}
            for graph_id in handles.graph_ids()
            if (binding := handles.binding(graph_id=graph_id)) is not None
        ]
        initialization = self._initialization

        def run(*, raw_arguments: Any, deadline: CallDeadline) -> ToolOutcome:
            """Run the tool and convert its result for the loop."""
            outcome = tool.run(raw_arguments=raw_arguments, deadline=deadline)
            if outcome.error is not None:
                return outcome
            return ToolOutcome(
                items=[*outcome.items, *graph_items],
                incomplete=outcome.incomplete or initialization.incomplete,
                reasons=merge_reasons(outcome.reasons, initialization.reasons),
                notes=(*outcome.notes, *initialization.notes),
            )

        return AgentTool(name=tool.name, description=tool.description, parameters=tool.parameters, run=run)

    def _runner(self, *, tool: GraphToolName) -> ToolRunner:
        """A tool runner that sends the call through the executor."""
        executor = self._executor

        def run(*, raw_arguments: Any, deadline: CallDeadline) -> ToolOutcome:
            result = executor.execute(tool=tool, raw_arguments=raw_arguments, deadline=deadline)
            if result.error is not None:
                return ToolOutcome.failed(error=result.error)
            return ToolOutcome(items=result.items, incomplete=bool(result.reasons), reasons=result.reasons)

        return run

    def _revalidate(self, *, records: Sequence[ToolRecord]) -> tuple[dict[tuple[str, str], GraphFact], Revalidated]:
        """Check the facts and entity lookups the model was shown against the library as it is now."""
        known = self._ledger.facts()
        keys = delivered_fact_keys(records=records)
        delivered = {key: known[key] for key in keys if key in known}
        checked = self._revalidator.revalidate(
            facts=delivered, lookups=self._ledger.lookups(), deadline=CallDeadline.start()
        )
        unknown = {key for key in keys if key not in known}
        if unknown:
            checked = Revalidated(
                surviving=checked.surviving, lost=checked.lost | unknown, lost_lookups=checked.lost_lookups
            )
        return delivered, checked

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
