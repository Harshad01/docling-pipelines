# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The card tool of the agent: which documents the library holds."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.agent.agent_tool import AgentTool, ToolOutcome
from docpipe.core.retrieval.agent.table_tools import TableTools
from docpipe.core.retrieval.application.library_cards import LibraryCards
from docpipe.core.retrieval.application.library_tables import LibraryTables

LIST_DOCUMENTS = "list_documents"


class ListDocumentsArguments(BaseModel):
    """Arguments of ``list_documents``."""

    model_config = ConfigDict(extra="forbid", strict=True)

    kind: str | None = Field(
        default=None, min_length=1, max_length=200, pattern=r"\S", description="Only this kind, from describe_library."
    )
    words: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        pattern=r"\S",
        description="Only documents with all of these words in their name, kind, title or summary.",
    )
    offset: int = Field(default=0, ge=0, description="Where to start: 0, or next_offset of the previous page.")


class CardTools:
    """Builds the card tool over the library cards of one run."""

    @staticmethod
    def build(*, cards: LibraryCards, tables: LibraryTables) -> AgentTool:
        """Return ``list_documents``. ``tables`` records which documents the agent was shown."""

        def list_documents(*, arguments: ListDocumentsArguments, deadline: CallDeadline) -> ToolOutcome:
            result = cards.list_documents(
                kind=arguments.kind, words=arguments.words, offset=arguments.offset, deadline=deadline
            )
            return TableTools.deliver(tables=tables, result=result, deadline=deadline)

        return AgentTool.typed(
            name=LIST_DOCUMENTS,
            description="List the documents of the library with their name, kind, title and summary, page by page. "
            "Use it to see which documents exist or to find one before you search its text.",
            arguments=ListDocumentsArguments,
            handler=list_documents,
        )
