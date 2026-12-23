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
    StrictInt,
    field_validator,
    model_serializer,
    model_validator,
)

AgentToolName = Literal[
    "describe_library",
    "vector_search",
    "list_documents",
    "list_tables",
    "read_table_rows",
    "calculate_table_column",
    "find_entities",
    "expand_entity",
    "find_path",
    "get_facts",
    "get_chunk_context",
]

GraphToolName = Literal["find_entities", "expand_entity", "find_path", "get_facts", "get_chunk_context"]
# A library search reads facts as `search_facts`.
GraphCallName = Literal[GraphToolName, "search_facts"]
GraphReason = Literal[
    "result_limit",
    "fanout_limit",
    "candidate_limit",
    "output_limit",
    "deadline",
    "unavailable",
    "source_unavailable",
]

_GRAPH_FIELDS = ("graph_evidence", "graph_coverage")
_EXACT = ConfigDict(extra="forbid")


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


class GraphRoleResponse(BaseModel):
    """One ordered role of a fact."""

    model_config = _EXACT

    role: str
    entity_id: str


class GraphEvidenceEntryResponse(BaseModel):
    """One authorized source chunk behind a fact. Every key is required; unknown values are null."""

    model_config = _EXACT

    document_id: str
    chunk_sequence_number: StrictInt
    quote: str
    quote_start: StrictInt | None
    quote_end: StrictInt | None
    source_refs: list[str]
    pages: list[StrictInt] | None
    source_text: str
    document_name: str | None
    document_location: str | None

    @field_validator("pages")
    @classmethod
    def _pages_are_null_or_distinct(cls, pages: list[int] | None) -> list[int] | None:
        """Native pages are never an empty placeholder and never repeat."""
        if pages is not None and (not pages or len(set(pages)) != len(pages)):
            msg = "pages must be null or a nonempty list without duplicates"
            raise ValueError(msg)
        return pages


class GraphFactResponse(BaseModel):
    """An accepted fact with the evidence a client can cite."""

    model_config = _EXACT

    graph_id: str
    fact_id: str
    document_id: str
    statement: str
    predicate: str
    roles: list[GraphRoleResponse]
    attributes_json: str
    anchor_kind: Literal["entity", "document"]
    anchor_id: str
    sources: list[Literal["structure", "open_llm", "schema_llm"]]
    evidence: list[GraphEvidenceEntryResponse] = Field(min_length=1)


class GraphPathStepResponse(BaseModel):
    """One fact of a path with the roles that join its two entities."""

    model_config = _EXACT

    from_entity_id: str
    from_role: str
    fact: GraphFactResponse
    to_role: str
    to_entity_id: str


class GraphPathItemResponse(BaseModel):
    """A path of one or two facts."""

    model_config = _EXACT

    entity_ids: list[str] = Field(min_length=2, max_length=3)
    steps: list[GraphPathStepResponse] = Field(min_length=1, max_length=2)


class GraphChunkItemResponse(BaseModel):
    """A visited chunk of ``get_chunk_context`` with the facts and entity IDs it contributed."""

    model_config = _EXACT

    document_id: str
    chunk_sequence_number: StrictInt
    seed: bool
    facts: list[GraphFactResponse]
    entity_ids: list[str]


class GraphCallCoverageResponse(BaseModel):
    """Completeness of one graph call."""

    model_config = _EXACT

    graph_id: str
    tool: GraphCallName
    incomplete: bool
    reasons: list[GraphReason]


class GraphCoverageResponse(BaseModel):
    """Completeness of all graph work of a run. Incomplete exactly when there is a reason."""

    model_config = _EXACT

    incomplete: bool
    reasons: list[GraphReason]
    calls: list[GraphCallCoverageResponse]

    @model_validator(mode="after")
    def _incomplete_means_reasons(self) -> "GraphCoverageResponse":
        """Incomplete coverage and a non-empty reason list always go together."""
        if self.incomplete != bool(self.reasons):
            msg = "incomplete must be true exactly when reasons is not empty"
            raise ValueError(msg)
        return self


class AgentAdditionalInfoResponse(BaseModel):
    """Extra response data. The graph keys exist in the graph arm only, so a None value leaves the key out."""

    agent_trace: list[AgentTraceEntryResponse]
    agent_budget: AgentBudgetResponse
    graph_evidence: list[GraphFactResponse] | None = None
    graph_coverage: GraphCoverageResponse | None = None

    @model_validator(mode="after")
    def _check_graph_fields_pair(self) -> "AgentAdditionalInfoResponse":
        """Refuse a half-set pair of graph fields: both must be present or both None."""
        has_evidence = self.graph_evidence is not None
        has_coverage = self.graph_coverage is not None
        if has_evidence != has_coverage:
            msg = "graph_evidence and graph_coverage must either both be present or both be None"
            raise ValueError(msg)
        keys = [(fact.graph_id, fact.fact_id) for fact in self.graph_evidence or []]
        if len(set(keys)) != len(keys):
            msg = "graph_evidence must hold each (graph_id, fact_id) once"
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

    @model_validator(mode="after")
    def _incomplete_graph_coverage_is_not_success(self) -> "AgentSearchResponse":
        """Incomplete graph coverage makes the response partial; it never stays a plain success."""
        coverage = self.additional_info.graph_coverage
        if coverage is not None and coverage.incomplete and self.status == AgentSearchStatus.SUCCESS:
            msg = "incomplete graph coverage cannot come with status success"
            raise ValueError(msg)
        return self
