# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The real run callback of the interim agent host: one question over one library."""

from collections.abc import Sequence

from docpipe.core.ports.llm_tool_calling_port import LLMToolCallingPort
from docpipe.core.retrieval.agent.agent_loop import AgentLoop, LoopResult, ToolRecord
from docpipe.core.retrieval.agent.baseline_tools import BaselineTools
from docpipe.core.retrieval.agent.citation_guard import CitationGuard
from docpipe.core.retrieval.agent.extension import AgentExtension
from docpipe.core.retrieval.agent.prompt_host import PromptHost
from docpipe.core.retrieval.application.agent_host_settings import AgentLimits
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import (
    AgentRunRequest,
    AgentRunResult,
    AgentRunStatus,
    VectorHit,
    VectorResult,
)

_VECTOR_SEARCH = "vector_search"


class RetrievalAgentRunner:
    """Answers a question with the baseline tools, plus the tools of an extension when one is wired.

    Both arms use this class with the same model, retriever and limits; the graph arm only passes an
    ``extension``.
    """

    def __init__(
        self,
        *,
        llm: LLMToolCallingPort,
        retriever: VectorRetriever,
        limits: AgentLimits,
        extension: AgentExtension | None = None,
    ) -> None:
        self._llm = llm
        self._retriever = retriever
        self._limits = limits
        self._extension = extension

    async def __call__(self, request: AgentRunRequest) -> AgentRunResult:
        """Run the loop, then keep only citations of documents the run retrieved."""
        tools = BaselineTools.build(retriever=self._retriever, request=request)
        if self._extension is not None:
            tools.extend(self._extension.tools_for_run(request))
        fragment = self._extension.prompt_fragment if self._extension else None
        outcome = await AgentLoop(llm=self._llm, limits=self._limits).run(
            system_prompt=PromptHost.system_prompt(fragment=fragment),
            user_prompt=request.query,
            synthesis_prompt=PromptHost.synthesis_prompt(),
            tools=tools,
        )
        results = self._vector_results(records=outcome.records, limit=request.limit)
        generated_text, status = self._answer_and_status(outcome=outcome, has_results=bool(results))
        return AgentRunResult(
            generated_text=generated_text,
            results=results,
            status=status,
            trace=outcome.trace,
            budget=outcome.budget,
        )

    @staticmethod
    def _answer_and_status(*, outcome: LoopResult, has_results: bool) -> tuple[str | None, AgentRunStatus]:
        """An answer is kept only with citations of retrieved documents; a lost answer is partial or an error."""
        if outcome.answer is None:
            return None, AgentRunStatus.PARTIAL if has_results else AgentRunStatus.ERROR
        retrieved = {
            item["document_id"]
            for record in outcome.records
            for item in record.items
            if isinstance(item.get("document_id"), str)
        }
        guarded = CitationGuard.apply(text=outcome.answer, retrieved_document_ids=retrieved)
        is_partial = outcome.incomplete or guarded.rejected > 0
        return guarded.text, AgentRunStatus.PARTIAL if is_partial else AgentRunStatus.SUCCESS

    @staticmethod
    def _vector_results(*, records: Sequence[ToolRecord], limit: int) -> list[VectorResult]:
        """Group the hits the model saw by document set: best score per passage, at most ``limit`` per set."""
        best: dict[str, dict[tuple[str, str | None], VectorHit]] = {}
        for record in records:
            if record.tool != _VECTOR_SEARCH:
                continue
            for item in record.items:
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
