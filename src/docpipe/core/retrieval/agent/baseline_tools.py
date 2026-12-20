# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The two tools every arm has: ``describe_library`` and ``vector_search``. SQL tools are not offered."""

from pydantic import BaseModel, ConfigDict, Field

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.agent_tool import AgentTool, ToolOutcome
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest

_STRICT = ConfigDict(extra="forbid", strict=True)


class DescribeLibraryArguments(BaseModel):
    """``describe_library`` takes no arguments."""

    model_config = _STRICT


class VectorSearchArguments(BaseModel):
    """Arguments of ``vector_search``."""

    model_config = _STRICT

    query: str = Field(min_length=1, max_length=512, pattern=r"\S", description="What to look for, in plain words.")
    limit: int | None = Field(
        default=None, ge=1, description="Most hits per document set; the default is the request limit."
    )


class BaselineTools:
    """Builds the baseline tools for one run, bound to its library and caller."""

    @staticmethod
    def build(*, retriever: VectorRetriever, request: AgentRunRequest) -> list[AgentTool]:
        """Return ``describe_library`` and ``vector_search`` for this run."""

        def describe_library(*, arguments: DescribeLibraryArguments, deadline: CallDeadline) -> ToolOutcome:
            if deadline.expired():
                return ToolOutcome(incomplete=True, reasons=("deadline",))
            description = retriever.describe(library_id=request.document_library_id)
            items = [
                {
                    "document_set_id": document_set.document_set_id,
                    "purpose": document_set.purpose,
                    "summary": document_set.summary,
                    "language": document_set.language,
                    "vector_search": "available" if document_set.searchable else "unavailable",
                }
                for document_set in description.sets
            ]
            return ToolOutcome(
                items=items,
                incomplete=bool(description.notes),
                reasons=("unavailable",) if description.notes else (),
                notes=description.notes,
            )

        def vector_search(*, arguments: VectorSearchArguments, deadline: CallDeadline) -> ToolOutcome:
            limit = min(arguments.limit or request.limit, request.limit)
            outcome = retriever.search(
                library_id=request.document_library_id,
                query=arguments.query,
                limit=limit,
                caller=request.owner,
                deadline=deadline,
            )
            items = [
                {
                    "document_set_id": result.document_set_id,
                    "document_id": hit.document_id,
                    "text": hit.text,
                    "score": hit.score,
                }
                for result in outcome.results
                for hit in result.hits
            ]
            return ToolOutcome(items=items, incomplete=outcome.incomplete, reasons=outcome.reasons, notes=outcome.notes)

        return [
            AgentTool.typed(
                name="describe_library",
                description="List the document sets of the library with their purpose and whether they can be searched.",
                arguments=DescribeLibraryArguments,
                handler=describe_library,
            ),
            AgentTool.typed(
                name="vector_search",
                description="Search the library by meaning. Returns passages with their document_id and score.",
                arguments=VectorSearchArguments,
                handler=vector_search,
            ),
        ]
