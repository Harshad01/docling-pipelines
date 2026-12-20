# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""RetrievalAgentMapper - conversion between the agent run domain types and the route DTOs."""

from docpipe.api.dto.retrieval_dto import (
    AgentAdditionalInfoResponse,
    AgentBudgetResponse,
    AgentSearchRequest,
    AgentSearchResponse,
    AgentSearchStatus,
    AgentTraceEntryResponse,
    VectorHitResponse,
    VectorResultMetadataResponse,
    VectorResultResponse,
)
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest, AgentRunResult


class RetrievalAgentMapper:
    """Static mapper for the interim agent routes.

    Fields are copied one by one, so a field added to a domain type reaches the API only when it is added here.
    """

    @staticmethod
    def to_run_request(*, body: AgentSearchRequest, owner: str, default_limit: int) -> AgentRunRequest:
        """Bind a validated body to its owner and resolve the result limit."""
        requested_limit = body.search_config.limit if body.search_config else None
        return AgentRunRequest(
            owner=owner,
            document_library_id=body.document_library_id,
            query=body.query,
            limit=default_limit if requested_limit is None else requested_limit,
        )

    @staticmethod
    def to_response(*, query_id: str, result: AgentRunResult, run_ms: int) -> AgentSearchResponse:
        """Convert a finished run to the terminal poll body."""
        return AgentSearchResponse(
            request_id=query_id,
            generated_text=result.generated_text,
            results=[
                VectorResultResponse(
                    data=[
                        VectorHitResponse(document_id=hit.document_id, text=hit.text, score=hit.score)
                        for hit in item.hits
                    ],
                    metadata=VectorResultMetadataResponse(document_set_id=item.document_set_id),
                )
                for item in result.results
            ],
            status=AgentSearchStatus(result.status.value),
            execution_time=run_ms,
            additional_info=AgentAdditionalInfoResponse(
                agent_trace=[
                    AgentTraceEntryResponse(
                        step=step.step,
                        tool=step.tool,
                        item_count=step.item_count,
                        incomplete=step.incomplete,
                        duration_ms=step.duration_ms,
                    )
                    for step in result.trace
                ],
                agent_budget=AgentBudgetResponse(
                    llm_calls=result.budget.llm_calls,
                    max_llm_calls=result.budget.max_llm_calls,
                    tool_calls=result.budget.tool_calls,
                    max_tool_calls=result.budget.max_tool_calls,
                    input_tokens=result.budget.input_tokens,
                    output_tokens=result.budget.output_tokens,
                    elapsed_ms=result.budget.elapsed_ms,
                    max_elapsed_ms=result.budget.max_elapsed_ms,
                ),
                graph_evidence=(
                    [dict(item) for item in result.graph_evidence] if result.graph_evidence is not None else None
                ),
                graph_coverage=dict(result.graph_coverage) if result.graph_coverage is not None else None,
            ),
        )
