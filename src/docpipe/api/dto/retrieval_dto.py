# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""DTOs of the interim retrieval agent submit and poll routes."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

AgentToolName = Literal[
    "describe_library",
    "vector_search",
    "find_entities",
    "expand_entity",
    "find_path",
    "get_facts",
    "get_chunk_context",
]

_GRAPH_FIELDS = ("graph_evidence", "graph_coverage")


class AgentSearchStatus(StrEnum):
    """Outcome of a finished run."""

    SUCCESS = "success"
    PARTIAL = "partial"
    ERROR = "error"


class AgentSearchConfig(BaseModel):
    """Search options of a request."""

    limit: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        le=100,
        description="Maximum number of vector results; the configured default applies when omitted",
    )


class AgentSearchRequest(BaseModel):
    """Body of ``POST /v2/retrieval/agent/search``. Unknown fields are ignored."""

    model_config = ConfigDict(populate_by_name=True)

    document_library_id: str = Field(min_length=1, max_length=256, description="Library to search")
    query: str = Field(min_length=1, max_length=2048, description="Question to answer")
    search_config: AgentSearchConfig | None = Field(default=None, alias="searchConfig")

    @field_validator("query")
    @classmethod
    def _reject_blank_query(cls, value: str) -> str:
        """Refuse a query that holds only whitespace."""
        if not value.strip():
            msg = "query must not be blank"
            raise ValueError(msg)
        return value


class AgentJobResponse(BaseModel):
    """Body of the ``202`` answers: the accepted submit and a poll of a job that is still running."""

    query_id: str
    status: Literal["pending"] = "pending"


class VectorHitResponse(BaseModel):
    """One vector hit."""

    document_id: str
    text: str | None
    score: float


class VectorResultMetadataResponse(BaseModel):
    """Where a vector result came from."""

    document_set_id: str


class VectorResultResponse(BaseModel):
    """Vector hits of one document set."""

    source: Literal["vector"] = "vector"
    data: list[VectorHitResponse]
    metadata: VectorResultMetadataResponse


class AgentTraceEntryResponse(BaseModel):
    """One tool call of the run."""

    step: int
    tool: AgentToolName
    item_count: int
    incomplete: bool
    duration_ms: int


class AgentBudgetResponse(BaseModel):
    """Spent and allowed budget of the run."""

    llm_calls: int
    max_llm_calls: int
    tool_calls: int
    max_tool_calls: int
    input_tokens: int
    output_tokens: int
    elapsed_ms: int
    max_elapsed_ms: int


class AgentAdditionalInfoResponse(BaseModel):
    """Extra response data. The graph keys exist in the graph arm only, so a None value leaves the key out."""

    agent_trace: list[AgentTraceEntryResponse]
    agent_budget: AgentBudgetResponse
    graph_evidence: list[dict[str, Any]] | None = None
    graph_coverage: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _check_graph_fields_pair(self) -> "AgentAdditionalInfoResponse":
        """Refuse a half-set pair of graph fields: both must be present or both None."""
        has_evidence = self.graph_evidence is not None
        has_coverage = self.graph_coverage is not None
        if has_evidence != has_coverage:
            msg = "graph_evidence and graph_coverage must either both be present or both be None"
            raise ValueError(msg)
        return self

    @model_serializer(mode="wrap")
    def _omit_absent_graph_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Leave the graph fields out of the body when the run produced none."""
        data: dict[str, Any] = handler(self)
        for key in _GRAPH_FIELDS:
            if data.get(key) is None:
                data.pop(key, None)
        return data


class AgentSearchResponse(BaseModel):
    """Body of the ``200`` answer of a finished run."""

    request_id: str
    generated_text: str | None
    results: list[VectorResultResponse]
    status: AgentSearchStatus
    execution_time: int = Field(description="Whole milliseconds of the run, without the wait in the queue")
    additional_info: AgentAdditionalInfoResponse
