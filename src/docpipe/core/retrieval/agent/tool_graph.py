# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Typed, strictly validated graph retrieval tool callables and dispatch."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields
from typing import Annotated, Any, Literal, get_args, get_origin, get_type_hints

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, create_model, model_validator

from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphReadPort
from docpipe.core.operators.graph.domain.read_contract import (
    DEFAULT_CHUNK_NEIGHBORS,
    DEFAULT_EXPAND_ENTITY_LIMIT,
    DEFAULT_FIND_ENTITIES_LIMIT,
    DEFAULT_FIND_PATH_LIMIT,
    MAX_CHUNK_NEIGHBORS,
    MAX_CHUNK_REFS_INPUT,
    MAX_EXPAND_ENTITY_LIMIT,
    MAX_FACT_IDS_INPUT,
    MAX_FIND_ENTITIES_LIMIT,
    MAX_FIND_PATH_LIMIT,
    MAX_ID_LENGTH,
    MAX_NAME_LENGTH,
    CallDeadline,
    ChunkItem,
    ChunkRef,
    DocumentId,
    EntityId,
    EntityItem,
    FactIds,
    FactSelector,
    GraphFact,
    GraphId,
    GraphToolName,
    PathItem,
    ReadEnvelope,
    ReadScope,
    RecordBudget,
)
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

ToolErrorCode = Literal["invalid_arguments", "unknown_graph"]

_INVALID_ARGS_MSG = "Invalid arguments for tool."
_UNKNOWN_TOOL_MSG = "Unknown graph tool."
_ARGS_NOT_MAPPING_MSG = "Tool arguments must be an object."
_UNKNOWN_GRAPH_MSG = "Graph handle is unavailable."
_DISTINCT_ENDPOINTS_MSG = "start_entity_id and end_entity_id must be distinct."
_EXACTLY_ONE_SELECTOR_MSG = "Provide exactly one of fact_ids or document_id."
_FIXED_VALIDATION_MESSAGES = frozenset({_DISTINCT_ENDPOINTS_MSG, _EXACTLY_ONE_SELECTOR_MSG})

_STRICT_CONFIG = ConfigDict(strict=True, extra="forbid")


def _require_non_blank(value: str) -> str:
    """Reject empty or whitespace-only strings."""
    if not value.strip():
        raise ValueError("must be non-blank")
    return value


def _require_unique_ids(values: list[str]) -> list[str]:
    """Reject duplicate fact IDs within a single selector."""
    if len(set(values)) != len(values):
        raise ValueError("must be unique")
    return values


ToolId = Annotated[str, Field(min_length=1, max_length=MAX_ID_LENGTH), AfterValidator(_require_non_blank)]
ToolName = Annotated[str, Field(min_length=1, max_length=MAX_NAME_LENGTH), AfterValidator(_require_non_blank)]
FindEntitiesLimit = Annotated[int, Field(ge=1, le=MAX_FIND_ENTITIES_LIMIT)]
ExpandEntityLimit = Annotated[int, Field(ge=1, le=MAX_EXPAND_ENTITY_LIMIT)]
FindPathLimit = Annotated[int, Field(ge=1, le=MAX_FIND_PATH_LIMIT)]
FactIdsArg = Annotated[
    list[ToolId],
    Field(min_length=1, max_length=MAX_FACT_IDS_INPUT, json_schema_extra={"uniqueItems": True}),
    AfterValidator(_require_unique_ids),
]
ChunkNeighbors = Annotated[int, Field(ge=0, le=MAX_CHUNK_NEIGHBORS)]
ChunkRefList = Annotated[list[ChunkRef], Field(min_length=1, max_length=MAX_CHUNK_REFS_INPUT)]
NonNegativeInt = Annotated[int, Field(ge=0)]


@dataclass(frozen=True, kw_only=True)
class GraphToolTarget:
    """Server-bound dependencies for one resolved graph handle."""

    graph_port: GraphReadPort
    scope: ReadScope
    verifier: ChunkBindingVerifier


@dataclass(frozen=True, kw_only=True)
class GraphToolError:
    """Bounded error returned without echoing raw inputs or exception details."""

    error: ToolErrorCode
    tool: GraphToolName | None
    message: str


type GraphToolResult = ReadEnvelope[Any] | GraphToolError


@dataclass(frozen=True, kw_only=True)
class GraphToolBundle:
    """Bound graph tool callables, generated JSON schemas, and strict dispatch."""

    find_entities: Callable[..., ReadEnvelope[EntityItem] | GraphToolError]
    expand_entity: Callable[..., ReadEnvelope[GraphFact] | GraphToolError]
    find_path: Callable[..., ReadEnvelope[PathItem] | GraphToolError]
    get_facts: Callable[..., ReadEnvelope[GraphFact] | GraphToolError]
    get_chunk_context: Callable[..., ReadEnvelope[ChunkItem] | GraphToolError]
    schemas: dict[GraphToolName, dict[str, Any]]
    dispatch: Callable[..., GraphToolResult]


def _validate_find_path(model: Any) -> Any:
    """Require distinct start and end entity IDs."""
    if model.start_entity_id == model.end_entity_id:
        raise ValueError(_DISTINCT_ENDPOINTS_MSG)
    return model


def _validate_get_facts(model: Any) -> Any:
    """Require exactly one of ``fact_ids`` or ``document_id``."""
    if (model.fact_ids is not None) == (model.document_id is not None):
        raise ValueError(_EXACTLY_ONE_SELECTOR_MSG)
    return model


def _build_chunk_ref_model() -> type[BaseModel]:
    """Build a strict Pydantic input model matching domain ``ChunkRef`` fields."""
    field_types: dict[str, Any] = {
        "document_id": (ToolId, ...),
        "chunk_sequence_number": (NonNegativeInt, ...),
    }
    expected_names = {field.name for field in fields(ChunkRef)}
    if expected_names != set(field_types):
        raise RuntimeError("ChunkRef fields diverged from tool input schema")
    return create_model(ChunkRef.__name__, __config__=_STRICT_CONFIG, **field_types)


def _replace_chunk_ref(*, annotation: Any, chunk_ref_model: type[BaseModel]) -> Any:
    """Swap domain ``ChunkRef`` inside ``list`` / ``Annotated`` annotations with its strict model."""
    if annotation is ChunkRef:
        return chunk_ref_model
    origin = get_origin(annotation)
    if origin is Annotated:
        inner, *meta = get_args(annotation)
        replaced = _replace_chunk_ref(annotation=inner, chunk_ref_model=chunk_ref_model)
        return Annotated[(replaced, *meta)]
    if origin is list:
        (item_type,) = get_args(annotation)
        return list[_replace_chunk_ref(annotation=item_type, chunk_ref_model=chunk_ref_model)]  # type: ignore[misc]
    return annotation


class _GraphArgsBase(BaseModel):
    """Shared strict base model carrying the target ``graph_id`` handle."""

    model_config = _STRICT_CONFIG
    graph_id: ToolId


def _model_from_signature(
    *,
    name: str,
    fn: Callable[..., Any],
    chunk_ref_model: type[BaseModel],
    validator: Callable[[Any], Any] | None = None,
) -> type[_GraphArgsBase]:
    """Generate a strict Pydantic input model directly from a keyword-only function's annotations."""
    hints = get_type_hints(fn, include_extras=True)
    sig = inspect.signature(fn)
    model_fields: dict[str, Any] = {}
    for param_name, param in sig.parameters.items():
        if param.kind is not inspect.Parameter.KEYWORD_ONLY:
            raise TypeError(f"{name} parameter {param_name!r} must be keyword-only")
        annotation = _replace_chunk_ref(annotation=hints[param_name], chunk_ref_model=chunk_ref_model)
        default: Any = ... if param.default is inspect.Parameter.empty else param.default
        model_fields[param_name] = (annotation, default)
    validators: dict[str, Any] = {}
    if validator is not None:
        validators["check_invariants"] = model_validator(mode="after")(validator)
    return create_model(name, __base__=_GraphArgsBase, __validators__=validators, **model_fields)


def _validation_error(*, tool: GraphToolName, exc: ValidationError) -> GraphToolError:
    """Convert a Pydantic ``ValidationError`` into a safe error without echoing inputs."""
    for err in exc.errors(include_input=False):
        ctx_err = err.get("ctx", {}).get("error")
        if isinstance(ctx_err, ValueError) and str(ctx_err) in _FIXED_VALIDATION_MESSAGES:
            return GraphToolError(error="invalid_arguments", tool=tool, message=str(ctx_err))
    return GraphToolError(error="invalid_arguments", tool=tool, message=_INVALID_ARGS_MSG)


def _chunk_refs_for_python_call(*, chunks: Any) -> Any:
    """Allow direct Python callers to pass domain ``ChunkRef`` dataclasses without relaxing dict checks."""
    if type(chunks) is not list:
        return chunks
    return [
        {"document_id": item.document_id, "chunk_sequence_number": item.chunk_sequence_number}
        if type(item) is ChunkRef
        else item
        for item in chunks
    ]


def _invoke_tool(
    *,
    tool: GraphToolName,
    model: type[_GraphArgsBase],
    raw_args: Mapping[str, Any],
    target_resolver: Callable[[GraphId], GraphToolTarget | None],
    deadline: CallDeadline,
    call_port: Callable[[GraphToolTarget, _GraphArgsBase, GraphId], ReadEnvelope[Any]],
) -> ReadEnvelope[Any] | GraphToolError:
    """Validate arguments, resolve the handle, check deadline, and delegate to the port."""
    try:
        validated = model.model_validate(raw_args)
    except ValidationError as exc:
        return _validation_error(tool=tool, exc=exc)

    graph_id = GraphId(validated.graph_id)
    target = target_resolver(graph_id)
    if target is None:
        return GraphToolError(error="unknown_graph", tool=tool, message=_UNKNOWN_GRAPH_MSG)

    if deadline.expired():
        return ReadEnvelope(items=(), incomplete=True, reasons=("deadline",))

    try:
        return call_port(target, validated, graph_id)
    except TimeoutError as exc:
        logger.warning("Graph tool %s timed out with %s", tool, type(exc).__name__)
        return ReadEnvelope(items=(), incomplete=True, reasons=("deadline",))
    except Exception as exc:
        logger.warning("Graph tool %s failed with %s", tool, type(exc).__name__)
        return ReadEnvelope(items=(), incomplete=True, reasons=("unavailable",))


def _call_find_entities(
    *,
    target: GraphToolTarget,
    args: Any,
    graph_id: GraphId,
    deadline: CallDeadline,
    budget: RecordBudget,
) -> ReadEnvelope[EntityItem]:
    """Forward validated ``find_entities`` arguments to the graph port."""
    return target.graph_port.find_entities(
        graph_id=graph_id,
        scope=target.scope,
        name=args.name,
        entity_type=args.entity_type,
        limit=args.limit,
        verifier=target.verifier,
        deadline=deadline,
        budget=budget,
    )


def _call_expand_entity(
    *,
    target: GraphToolTarget,
    args: Any,
    graph_id: GraphId,
    deadline: CallDeadline,
    budget: RecordBudget,
) -> ReadEnvelope[GraphFact]:
    """Forward validated ``expand_entity`` arguments to the graph port."""
    return target.graph_port.expand_entity(
        graph_id=graph_id,
        scope=target.scope,
        entity_id=EntityId(args.entity_id),
        relation=args.relation,
        limit=args.limit,
        verifier=target.verifier,
        deadline=deadline,
        budget=budget,
    )


def _call_find_path(
    *,
    target: GraphToolTarget,
    args: Any,
    graph_id: GraphId,
    deadline: CallDeadline,
    budget: RecordBudget,
) -> ReadEnvelope[PathItem]:
    """Forward validated ``find_path`` arguments to the graph port."""
    return target.graph_port.find_path(
        graph_id=graph_id,
        scope=target.scope,
        start_entity_id=EntityId(args.start_entity_id),
        end_entity_id=EntityId(args.end_entity_id),
        limit=args.limit,
        verifier=target.verifier,
        deadline=deadline,
        budget=budget,
    )


def _call_get_facts(
    *,
    target: GraphToolTarget,
    args: Any,
    graph_id: GraphId,
    deadline: CallDeadline,
    budget: RecordBudget,
) -> ReadEnvelope[GraphFact]:
    """Forward validated ``get_facts`` selector arguments to the graph port."""
    selector: FactSelector = (
        FactIds(tuple(args.fact_ids)) if args.fact_ids is not None else DocumentId(args.document_id)
    )
    return target.graph_port.get_facts(
        graph_id=graph_id,
        scope=target.scope,
        selector=selector,
        verifier=target.verifier,
        deadline=deadline,
        budget=budget,
    )


def _call_get_chunk_context(
    *,
    target: GraphToolTarget,
    args: Any,
    graph_id: GraphId,
    deadline: CallDeadline,
    budget: RecordBudget,
) -> ReadEnvelope[ChunkItem]:
    """Forward validated ``get_chunk_context`` references to the graph port."""
    chunks = tuple(
        ChunkRef(document_id=item.document_id, chunk_sequence_number=item.chunk_sequence_number) for item in args.chunks
    )
    return target.graph_port.get_chunk_context(
        graph_id=graph_id,
        scope=target.scope,
        chunks=chunks,
        neighbors=args.neighbors,
        verifier=target.verifier,
        deadline=deadline,
        budget=budget,
    )


def _build_runners(
    *,
    deadline: CallDeadline,
    budget: RecordBudget,
) -> dict[GraphToolName, Callable[[GraphToolTarget, Any, GraphId], ReadEnvelope[Any]]]:
    """Bind call deadline and record budget to each port-forwarding helper."""

    def _bind(
        fn: Callable[..., ReadEnvelope[Any]],
    ) -> Callable[[GraphToolTarget, Any, GraphId], ReadEnvelope[Any]]:
        """Close over deadline and budget for one port call helper."""
        return lambda target, args, graph_id: fn(
            target=target, args=args, graph_id=graph_id, deadline=deadline, budget=budget
        )

    return {
        "find_entities": _bind(_call_find_entities),
        "expand_entity": _bind(_call_expand_entity),
        "find_path": _bind(_call_find_path),
        "get_facts": _bind(_call_get_facts),
        "get_chunk_context": _bind(_call_get_chunk_context),
    }


def _build_tool_models(
    *, callables: Mapping[GraphToolName, Callable[..., Any]]
) -> dict[GraphToolName, type[_GraphArgsBase]]:
    """Generate one strict Pydantic input model per graph tool callable."""
    chunk_ref_model = _build_chunk_ref_model()
    spec_table: tuple[tuple[GraphToolName, str, Callable[[Any], Any] | None], ...] = (
        ("find_entities", "FindEntitiesArgs", None),
        ("expand_entity", "ExpandEntityArgs", None),
        ("find_path", "FindPathArgs", _validate_find_path),
        ("get_facts", "GetFactsArgs", _validate_get_facts),
        ("get_chunk_context", "GetChunkContextArgs", None),
    )
    return {
        tool: _model_from_signature(
            name=model_name,
            fn=callables[tool],
            chunk_ref_model=chunk_ref_model,
            validator=validator,
        )
        for tool, model_name, validator in spec_table
    }


class _GraphToolSet:
    """Server-bound tool callables whose public signatures expose only model arguments."""

    def __init__(
        self,
        *,
        target_resolver: Callable[[GraphId], GraphToolTarget | None],
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> None:
        self._target_resolver = target_resolver
        self._deadline = deadline
        self._runners = _build_runners(deadline=deadline, budget=budget)
        self._models = _build_tool_models(
            callables={
                "find_entities": self.find_entities,
                "expand_entity": self.expand_entity,
                "find_path": self.find_path,
                "get_facts": self.get_facts,
                "get_chunk_context": self.get_chunk_context,
            }
        )

    @property
    def schemas(self) -> dict[GraphToolName, dict[str, Any]]:
        """Return generated strict JSON schemas keyed by tool name."""
        return {name: model.model_json_schema() for name, model in self._models.items()}

    def find_entities(
        self,
        *,
        graph_id: ToolId,
        name: ToolName,
        entity_type: ToolId | None = None,
        limit: FindEntitiesLimit = DEFAULT_FIND_ENTITIES_LIMIT,
    ) -> ReadEnvelope[EntityItem] | GraphToolError:
        """Look up visible entities by literal normalized name or alias substring."""
        return self._run(
            tool="find_entities",
            raw_args={"graph_id": graph_id, "name": name, "entity_type": entity_type, "limit": limit},
        )

    def expand_entity(
        self,
        *,
        graph_id: ToolId,
        entity_id: ToolId,
        relation: ToolId | None = None,
        limit: ExpandEntityLimit = DEFAULT_EXPAND_ENTITY_LIMIT,
    ) -> ReadEnvelope[GraphFact] | GraphToolError:
        """Return accepted grounded facts involving ``entity_id``."""
        return self._run(
            tool="expand_entity",
            raw_args={"graph_id": graph_id, "entity_id": entity_id, "relation": relation, "limit": limit},
        )

    def find_path(
        self,
        *,
        graph_id: ToolId,
        start_entity_id: ToolId,
        end_entity_id: ToolId,
        limit: FindPathLimit = DEFAULT_FIND_PATH_LIMIT,
    ) -> ReadEnvelope[PathItem] | GraphToolError:
        """Find visible Entity-role-Fact-role-Entity paths of at most two distinct facts."""
        return self._run(
            tool="find_path",
            raw_args={
                "graph_id": graph_id,
                "start_entity_id": start_entity_id,
                "end_entity_id": end_entity_id,
                "limit": limit,
            },
        )

    def get_facts(
        self,
        *,
        graph_id: ToolId,
        fact_ids: FactIdsArg | None = None,
        document_id: ToolId | None = None,
    ) -> ReadEnvelope[GraphFact] | GraphToolError:
        """Return accepted grounded facts selected by ``fact_ids`` or owning ``document_id``."""
        return self._run(
            tool="get_facts",
            raw_args={"graph_id": graph_id, "fact_ids": fact_ids, "document_id": document_id},
        )

    def get_chunk_context(
        self,
        *,
        graph_id: ToolId,
        chunks: ChunkRefList,
        neighbors: ChunkNeighbors = DEFAULT_CHUNK_NEIGHBORS,
    ) -> ReadEnvelope[ChunkItem] | GraphToolError:
        """Read seed chunks and up to ``neighbors`` same-document, same-revision neighbours."""
        return self._run(
            tool="get_chunk_context",
            raw_args={
                "graph_id": graph_id,
                "chunks": _chunk_refs_for_python_call(chunks=chunks),
                "neighbors": neighbors,
            },
        )

    def dispatch(self, *, tool_name: str, arguments: Any) -> GraphToolResult:
        """Validate ``arguments`` strictly and invoke the named graph tool."""
        if tool_name not in self._models:
            return GraphToolError(error="invalid_arguments", tool=None, message=_UNKNOWN_TOOL_MSG)
        typed_name: GraphToolName = tool_name  # type: ignore[assignment]
        if not isinstance(arguments, Mapping):
            return GraphToolError(error="invalid_arguments", tool=typed_name, message=_ARGS_NOT_MAPPING_MSG)
        return self._run(tool=typed_name, raw_args=arguments)

    def _run(self, *, tool: GraphToolName, raw_args: Mapping[str, Any]) -> GraphToolResult:
        """Delegate one tool call through validation, resolution, and port execution."""
        return _invoke_tool(
            tool=tool,
            model=self._models[tool],
            raw_args=raw_args,
            target_resolver=self._target_resolver,
            deadline=self._deadline,
            call_port=self._runners[tool],
        )


def build_graph_tools(
    *,
    target_resolver: Callable[[GraphId], GraphToolTarget | None],
    deadline: CallDeadline,
    budget: RecordBudget,
) -> GraphToolBundle:
    """Bind server-side dependencies and return the five typed graph tools, schemas, and dispatch."""
    tool_set = _GraphToolSet(target_resolver=target_resolver, deadline=deadline, budget=budget)
    return GraphToolBundle(
        find_entities=tool_set.find_entities,
        expand_entity=tool_set.expand_entity,
        find_path=tool_set.find_path,
        get_facts=tool_set.get_facts,
        get_chunk_context=tool_set.get_chunk_context,
        schemas=tool_set.schemas,
        dispatch=tool_set.dispatch,
    )
