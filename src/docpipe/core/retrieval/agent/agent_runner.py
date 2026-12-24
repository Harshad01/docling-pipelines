# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The real run callback of the interim agent host: one question over one library."""

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import replace

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.ports.llm_tool_calling_port import LLMToolCallingPort
from docpipe.core.retrieval.agent.agent_loop import AgentLoop, LoopResult, ToolRecord
from docpipe.core.retrieval.agent.baseline_tools import BaselineTools
from docpipe.core.retrieval.agent.citation_guard import CitationGuard
from docpipe.core.retrieval.agent.extension import AgentExtension, ExtensionDelivery, ExtensionRun
from docpipe.core.retrieval.agent.graph_citations import FACT_KEY
from docpipe.core.retrieval.agent.prompt_host import PromptHost
from docpipe.core.retrieval.agent.table_tools import TABLE_TOOL_NAMES
from docpipe.core.retrieval.application.agent_host_settings import AgentLimits
from docpipe.core.retrieval.application.library_cards import LibraryCards
from docpipe.core.retrieval.application.library_tables import LibraryTables, LibraryTableSource
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import (
    AgentRunRequest,
    AgentRunResult,
    AgentRunStatus,
    VectorHit,
    VectorResult,
)
from docpipe.core.retrieval.domain.ports.source_card_read import SourceCardReadPort
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_VECTOR_SEARCH = "vector_search"
# ``list_documents`` is not here: a card is generated text, so it cannot back a citation.
_DOCUMENT_TOOLS = frozenset({_VECTOR_SEARCH, *TABLE_TOOL_NAMES})
_SOURCES_CHANGED = (
    "Documents behind this answer changed or can no longer be read, so no answer is given. Please ask again."
)


class RetrievalAgentRunner:
    """Answers a question with the baseline tools, plus the tools of an extension when one is wired.

    Both arms use this class with the same model, retriever and limits; the graph arm only passes an
    ``extension``. The time budget starts before the extension starts and ends after it has delivered.
    """

    def __init__(
        self,
        *,
        llm: LLMToolCallingPort,
        retriever: VectorRetriever,
        limits: AgentLimits,
        table_source: LibraryTableSource | None = None,
        card_reader: SourceCardReadPort | None = None,
        extension: AgentExtension | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._llm = llm
        self._retriever = retriever
        self._limits = limits
        self._table_source = table_source
        self._card_reader = card_reader
        self._extension = extension
        self._clock = clock

    async def __call__(self, request: AgentRunRequest) -> AgentRunResult:
        """Run the loop, then keep only citations of documents and chunks the run retrieved."""
        started_at = self._clock()
        tables = self._open_tables(request=request)
        tools = BaselineTools.build(
            retriever=self._retriever, request=request, tables=tables, cards=self._open_cards(tables=tables)
        )
        session = await self._start_session(request=request, started_at=started_at)
        try:
            tools = list(await asyncio.to_thread(session.tools, baseline=tools))
            outcome = await AgentLoop(llm=self._llm, limits=self._limits, clock=self._clock).run(
                system_prompt=PromptHost.system_prompt(fragment=session.prompt_fragment),
                user_prompt=request.query,
                tool_reminder=PromptHost.tool_reminder(),
                synthesis_prompt=PromptHost.synthesis_prompt(),
                tools=tools,
                before_synthesis=lambda records, seconds: session.before_synthesis(records=records, seconds=seconds),
                started_at=started_at,
            )
            delivery = await asyncio.to_thread(
                session.finish,
                answer=outcome.answer,
                records=outcome.records,
                incomplete=outcome.incomplete,
                seconds=self._remaining_seconds(started_at=started_at),
            )
            delivery = await self._withhold_stale(delivery=delivery, tables=tables, started_at=started_at)
        finally:
            session.close()
        budget = replace(outcome.budget, elapsed_ms=self._elapsed_ms(started_at=started_at))
        results = self._vector_results(records=outcome.records, limit=request.limit)
        has_table_results = any(record.tool in TABLE_TOOL_NAMES and record.items for record in outcome.records)
        generated_text, status = self._answer_and_status(
            outcome=outcome,
            delivery=delivery,
            has_results=bool(results) or bool(delivery.graph_evidence) or has_table_results,
        )
        return AgentRunResult(
            generated_text=generated_text,
            results=results,
            status=status,
            trace=outcome.trace,
            budget=budget,
            graph_evidence=delivery.graph_evidence,
            graph_coverage=delivery.graph_coverage,
        )

    def _open_tables(self, *, request: AgentRunRequest) -> LibraryTables | None:
        """The table reads of this run, or None when the document set store does not offer them."""
        if self._table_source is None:
            return None
        return self._table_source.open_run(library_id=request.document_library_id, caller=request.owner)

    def _open_cards(self, *, tables: LibraryTables | None) -> LibraryCards | None:
        """The card reads of this run, or None when the document set store does not offer them."""
        if tables is None or self._card_reader is None:
            return None
        return LibraryCards(
            reader=self._card_reader, tables=tables, max_result_chars=self._limits.max_tool_result_chars
        )

    async def _withhold_stale(
        self, *, delivery: ExtensionDelivery, tables: LibraryTables | None, started_at: float
    ) -> ExtensionDelivery:
        """Replace the answer when a document that a table result or a document list showed is not the same any more.

        It may have been removed, replaced or revoked. A check that fails or does not finish in the time left counts as failed.
        """
        if delivery.answer is None or tables is None or not tables.has_evidence:
            return delivery
        deadline = self._deadline(started_at=started_at)
        check = asyncio.to_thread(tables.sources_hold, deadline=deadline)
        try:
            if await asyncio.wait_for(check, timeout=max(deadline.remaining(), 0.001)):
                return delivery
        except TimeoutError:
            logger.warning("The documents behind an answer could not be checked in time")
        except Exception as error:
            # The answer must not leave unchecked, whatever went wrong in the store.
            logger.warning("The documents behind an answer could not be checked: %s", type(error).__name__)
        return replace(delivery, answer=_SOURCES_CHANGED, incomplete=True)

    async def _start_session(self, *, request: AgentRunRequest, started_at: float) -> ExtensionRun:
        """The run state of the extension, or one that adds nothing when no extension is wired."""
        if self._extension is None:
            return ExtensionRun()
        return await asyncio.to_thread(self._extension.start_run, request, self._deadline(started_at=started_at))

    def _deadline(self, *, started_at: float) -> CallDeadline:
        """What is left of the run's time budget, at most the per-call cap; already over when nothing is left."""
        return CallDeadline.start(remaining_seconds=self._remaining_seconds(started_at=started_at))

    def _remaining_seconds(self, *, started_at: float) -> float:
        return self._limits.max_elapsed_ms / 1000 - (self._clock() - started_at)

    def _elapsed_ms(self, *, started_at: float) -> int:
        return int((self._clock() - started_at) * 1000)

    @staticmethod
    def _answer_and_status(
        *, outcome: LoopResult, delivery: ExtensionDelivery, has_results: bool
    ) -> tuple[str | None, AgentRunStatus]:
        """An answer is kept only with citations of retrieved documents; a lost answer is partial or an error."""
        if delivery.answer is None:
            return None, AgentRunStatus.PARTIAL if has_results else AgentRunStatus.ERROR
        # Graph records are left out: an extension names the documents it has revalidated.
        retrieved = {
            item["document_id"]
            for record in outcome.records
            if record.tool in _DOCUMENT_TOOLS
            for item in record.items
            if isinstance(item.get("document_id"), str)
        } | delivery.citable_document_ids
        guarded = CitationGuard.apply(
            text=delivery.answer, retrieved_document_ids=retrieved, retrieved_chunks=delivery.citable_chunks
        )
        is_partial = delivery.incomplete or guarded.rejected > 0
        return guarded.text, AgentRunStatus.PARTIAL if is_partial else AgentRunStatus.SUCCESS

    @staticmethod
    def _vector_results(*, records: Sequence[ToolRecord], limit: int) -> list[VectorResult]:
        """Group the hits the model saw by document set: best score per passage, at most ``limit`` per set."""
        best: dict[str, dict[tuple[str, str | None], VectorHit]] = {}
        for record in records:
            if record.tool != _VECTOR_SEARCH:
                continue
            for item in record.items:
                if FACT_KEY in item:
                    continue
                hit = VectorHit(document_id=item["document_id"], text=item["text"], score=item["score"])
                passages = best.setdefault(item["document_set_id"], {})
                key = (hit.document_id, hit.text)
                if key not in passages or passages[key].score < hit.score:
                    passages[key] = hit
        results = [
            VectorResult(
                document_set_id=set_id,
                hits=tuple(sorted(passages.values(), key=lambda hit: hit.score, reverse=True)[:limit]),
            )
            for set_id, passages in best.items()
        ]
        return sorted(results, key=lambda result: result.hits[0].score, reverse=True)
