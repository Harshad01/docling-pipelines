# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The tools every arm has: ``describe_library``, ``vector_search``, the card and the table tools. No SQL."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from docpipe.core.operators.graph.domain.read_contract import (
    MAX_ID_LENGTH,
    CallDeadline,
    ReasonCode,
    merge_reasons,
)
from docpipe.core.retrieval.agent.agent_tool import AgentTool, ToolOutcome
from docpipe.core.retrieval.agent.card_tools import CardTools
from docpipe.core.retrieval.agent.table_tools import TableTools
from docpipe.core.retrieval.application.library_cards import GENERATED_NOTE, LibraryCards
from docpipe.core.retrieval.application.library_tables import LibraryTables
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.agent_run import AgentRunRequest

_STRICT = ConfigDict(extra="forbid", strict=True)
# A very long file name must not push its passage over the size limit of a result.
_MAX_NAME_CHARS = 100


class DescribeLibraryArguments(BaseModel):
    """``describe_library`` takes no arguments."""

    model_config = _STRICT


class VectorSearchArguments(BaseModel):
    """Arguments of ``vector_search``."""

    model_config = _STRICT

    query: str = Field(min_length=1, max_length=512, pattern=r"\S", description="What to look for, in plain words.")
    document_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_ID_LENGTH,
        pattern=r"\S",
        description="Search only this document. Use a document_id that a tool returned.",
    )
    limit: int | None = Field(
        default=None, ge=1, description="Most hits per document set; the default is the request limit."
    )


class BaselineTools:
    """Builds the baseline tools for one run, bound to its library and caller."""

    @staticmethod
    def build(
        *,
        retriever: VectorRetriever,
        request: AgentRunRequest,
        tables: LibraryTables | None = None,
        cards: LibraryCards | None = None,
    ) -> list[AgentTool]:
        """Return the tools of this run.

        Without ``tables`` there are no counts and no table tools; without ``cards`` no kinds and no document list.
        """

        def describe_library(*, arguments: DescribeLibraryArguments, deadline: CallDeadline) -> ToolOutcome:
            if deadline.expired():
                return ToolOutcome(incomplete=True, reasons=("deadline",))
            description = retriever.describe(library_id=request.document_library_id)
            items: list[dict[str, Any]] = [
                {
                    "document_set_id": document_set.document_set_id,
                    "purpose": document_set.purpose,
                    "summary": document_set.summary,
                    "language": document_set.language,
                    "vector_search": "available" if document_set.searchable else "unavailable",
                }
                for document_set in description.sets
            ]
            notes = description.notes
            reasons: tuple[ReasonCode, ...] = ("unavailable",) if notes else ()
            if tables is not None:
                population = tables.population(deadline=deadline)
                counts = population.set_counts
                items = [
                    {"library_document_count": population.document_count},
                    *(item | {"document_count": counts.get(item["document_set_id"])} for item in items),
                ]
                reasons = merge_reasons(reasons, population.reasons)
                if cards is not None:
                    kind_items, card_reasons = cards.describe_sets(population=population, deadline=deadline)
                    # The agent loop cuts a long result from its end, so the kinds and their note come last.
                    items += [{"note": GENERATED_NOTE}, *kind_items]
                    reasons = merge_reasons(reasons, card_reasons)
            return ToolOutcome(items=items, incomplete=bool(reasons), reasons=reasons, notes=notes)

        def vector_search(*, arguments: VectorSearchArguments, deadline: CallDeadline) -> ToolOutcome:
            limit = min(arguments.limit or request.limit, request.limit)
            outcome = retriever.search(
                library_id=request.document_library_id,
                query=arguments.query,
                limit=limit,
                caller=request.owner,
                deadline=deadline,
                document_id=arguments.document_id,
            )
            items = [
                {
                    "document_set_id": result.document_set_id,
                    "document_id": hit.document_id,
                    **({"document_name": hit.document_name[:_MAX_NAME_CHARS]} if hit.document_name else {}),
                    "text": hit.text,
                    "score": hit.score,
                }
                for result in outcome.results
                for hit in result.hits
            ]
            return ToolOutcome(items=items, incomplete=outcome.incomplete, reasons=outcome.reasons, notes=outcome.notes)

        baseline = [
            AgentTool.typed(
                name="describe_library",
                description="List the document sets of the library with their purpose, how many documents they hold, "
                "of which kinds, and whether they can be searched.",
                arguments=DescribeLibraryArguments,
                handler=describe_library,
            ),
            AgentTool.typed(
                name="vector_search",
                description="Search the library by meaning. Returns the best passages with their document_id and "
                "score, never a complete list. Pass document_id to search inside one document.",
                arguments=VectorSearchArguments,
                handler=vector_search,
            ),
        ]
        if tables is None:
            return baseline
        if cards is not None:
            baseline.append(CardTools.build(cards=cards, tables=tables))
        return [*baseline, *TableTools.build(tables=tables)]
