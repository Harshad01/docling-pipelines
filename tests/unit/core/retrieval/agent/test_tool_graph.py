# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for typed graph tool schemas, strict validation, and dispatch."""

from __future__ import annotations

import inspect
import logging
from typing import Any

import pytest
from pydantic import TypeAdapter

from docpipe.core.operators.graph.domain.identity import canonical_entity_id
from docpipe.core.operators.graph.domain.ports.graph_read import ChunkBindingVerifier, GraphReadPort
from docpipe.core.operators.graph.domain.projection import ACL_UNPROTECTED, SetGrant
from docpipe.core.operators.graph.domain.read_contract import (
    DEFAULT_CHUNK_NEIGHBORS,
    DEFAULT_EXPAND_ENTITY_LIMIT,
    DEFAULT_FIND_ENTITIES_LIMIT,
    DEFAULT_FIND_PATH_LIMIT,
    GRAPH_TOOL_NAMES,
    MAX_ID_LENGTH,
    MAX_NAME_LENGTH,
    CallDeadline,
    ChunkItem,
    ChunkRef,
    DocumentId,
    EntityAlias,
    EntityId,
    EntityItem,
    EntitySourceRef,
    EvidenceEntry,
    FactIds,
    FactRole,
    FactSelector,
    GraphFact,
    GraphId,
    PathItem,
    PathStep,
    ReadEnvelope,
    ReadScope,
    RecordBudget,
    SourceGrant,
)
from docpipe.core.retrieval.agent.tool_graph import (
    GraphToolBundle,
    GraphToolError,
    GraphToolTarget,
    build_graph_tools,
)
from tests.unit.core.operators.graph.domain.boundary_fixtures import (
    DEFAULT_GRAPH_ID,
    DEFAULT_NAME_KEY,
    DEFAULT_NAMESPACE,
    MEMBER_A,
    MEMBER_B,
    first_chunk_51_facts_fixture,
    make_fact,
)

OTHER_GRAPH_ID = GraphId("graph-other")
RAW_CYPHER = "MATCH (n) RETURN n"
DRIVER_ERR = "driver-detail-internal-host-7687-private-db"


class _FakeVerifier:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def prove_chunk(
        self,
        *,
        grant: SetGrant,
        document_id: str,
        source_revision: str,
        chunk_sequence_number: int,
        graph_text: str | None,
        deadline: CallDeadline,
    ) -> tuple[SourceGrant, str] | None:
        self.calls.append({"grant": grant, "document_id": document_id, "seq": chunk_sequence_number})
        return None


class _FakeGraphPort(GraphReadPort):
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.responses: dict[str, ReadEnvelope[Any]] = {}
        self.errors: dict[str, Exception] = {}

    def _handle(self, *, method: str, kwargs: dict[str, Any]) -> ReadEnvelope[Any]:
        self.calls.append((method, kwargs))
        if method in self.errors:
            raise self.errors[method]
        return self.responses.get(method, ReadEnvelope(items=(), incomplete=False))

    def has_authorized_completed_document(
        self,
        *,
        scope: ReadScope,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[bool]:
        return self._handle(method="has_authorized_completed_document", kwargs={"scope": scope})

    def find_entities(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        name: str,
        entity_type: str | None = None,
        limit: int = DEFAULT_FIND_ENTITIES_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[EntityItem]:
        return self._handle(
            method="find_entities",
            kwargs={
                "graph_id": graph_id,
                "scope": scope,
                "name": name,
                "entity_type": entity_type,
                "limit": limit,
                "verifier": verifier,
                "deadline": deadline,
                "budget": budget,
            },
        )

    def expand_entity(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        entity_id: EntityId,
        relation: str | None = None,
        limit: int = DEFAULT_EXPAND_ENTITY_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[GraphFact]:
        return self._handle(
            method="expand_entity",
            kwargs={
                "graph_id": graph_id,
                "scope": scope,
                "entity_id": entity_id,
                "relation": relation,
                "limit": limit,
                "verifier": verifier,
                "deadline": deadline,
                "budget": budget,
            },
        )

    def find_path(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        start_entity_id: EntityId,
        end_entity_id: EntityId,
        limit: int = DEFAULT_FIND_PATH_LIMIT,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[PathItem]:
        return self._handle(
            method="find_path",
            kwargs={
                "graph_id": graph_id,
                "scope": scope,
                "start_entity_id": start_entity_id,
                "end_entity_id": end_entity_id,
                "limit": limit,
                "verifier": verifier,
                "deadline": deadline,
                "budget": budget,
            },
        )

    def get_facts(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        selector: FactSelector,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[GraphFact]:
        return self._handle(
            method="get_facts",
            kwargs={
                "graph_id": graph_id,
                "scope": scope,
                "selector": selector,
                "verifier": verifier,
                "deadline": deadline,
                "budget": budget,
            },
        )

    def search_facts(self, **kwargs):
        raise NotImplementedError

    def get_chunk_context(
        self,
        *,
        graph_id: GraphId,
        scope: ReadScope,
        chunks: tuple[ChunkRef, ...],
        neighbors: int = DEFAULT_CHUNK_NEIGHBORS,
        verifier: ChunkBindingVerifier,
        deadline: CallDeadline,
        budget: RecordBudget,
    ) -> ReadEnvelope[ChunkItem]:
        return self._handle(
            method="get_chunk_context",
            kwargs={
                "graph_id": graph_id,
                "scope": scope,
                "chunks": chunks,
                "neighbors": neighbors,
                "verifier": verifier,
                "deadline": deadline,
                "budget": budget,
            },
        )

    def close(self) -> None:
        return None


def _make_scope() -> ReadScope:
    grant = SetGrant(set_id="set-open", acl_state=ACL_UNPROTECTED, documents={"doc-a": "content:rev-a"})
    return ReadScope(library_id="lib-1", caller="alice", namespace=DEFAULT_NAMESPACE, grants=(grant,))


def _make_harness(
    *,
    remaining_seconds: float | None = None,
) -> tuple[GraphToolBundle, _FakeGraphPort, _FakeVerifier, list[GraphId], RecordBudget]:
    port = _FakeGraphPort()
    verifier = _FakeVerifier()
    resolved: list[GraphId] = []
    target = GraphToolTarget(graph_port=port, scope=_make_scope(), verifier=verifier)

    def _resolve(graph_id: GraphId) -> GraphToolTarget | None:
        resolved.append(graph_id)
        return target if graph_id == DEFAULT_GRAPH_ID else None

    budget = RecordBudget()
    deadline = CallDeadline.start(remaining_seconds=remaining_seconds)
    bundle = build_graph_tools(target_resolver=_resolve, deadline=deadline, budget=budget)
    return bundle, port, verifier, resolved, budget


def _assert_no_storage_calls(
    *,
    port: _FakeGraphPort,
    verifier: _FakeVerifier,
    resolved: list[GraphId],
    budget: RecordBudget,
) -> None:
    assert resolved == []
    assert port.calls == []
    assert verifier.calls == []
    assert budget.used == 0


def _make_entity(entity_id: str) -> EntityItem:
    return EntityItem(
        entity_id=entity_id,
        name="Acme",
        entity_type="company",
        matched_aliases=(
            EntityAlias(
                short_name="ACM",
                full_name="Acme",
                document_id="doc-a",
                chunk_sequence_number=0,
                quote="ACM",
                quote_start=0,
                quote_end=3,
                source_refs=(),
            ),
        ),
        sources=(
            EntitySourceRef(
                document_id="doc-a",
                chunk_sequence_number=0,
                quote="Acme",
                quote_start=0,
                quote_end=4,
                source_refs=(),
            ),
        ),
    )


class TestGeneratedSchemasAndSignatures:
    def test_bundle_exposes_five_keyword_only_tools_without_server_deps(self) -> None:
        bundle, *_ = _make_harness()
        expected_params = {
            "find_entities": ["graph_id", "name", "entity_type", "limit"],
            "expand_entity": ["graph_id", "entity_id", "relation", "limit"],
            "find_path": ["graph_id", "start_entity_id", "end_entity_id", "limit"],
            "get_facts": ["graph_id", "fact_ids", "document_id"],
            "get_chunk_context": ["graph_id", "chunks", "neighbors"],
        }
        assert tuple(bundle.schemas.keys()) == GRAPH_TOOL_NAMES
        for name, params in expected_params.items():
            fn = getattr(bundle, name)
            sig = inspect.signature(fn)
            assert list(sig.parameters.keys()) == params
            assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in sig.parameters.values())
            schema = bundle.schemas[name]
            assert schema["additionalProperties"] is False
            assert list(schema["properties"].keys()) == params

    def test_schema_bounds_and_defaults_match_spec(self) -> None:
        bundle, *_ = _make_harness()
        find_schema = bundle.schemas["find_entities"]
        assert find_schema["properties"]["name"]["maxLength"] == MAX_NAME_LENGTH
        assert find_schema["properties"]["limit"]["default"] == DEFAULT_FIND_ENTITIES_LIMIT
        assert (find_schema["properties"]["limit"]["minimum"], find_schema["properties"]["limit"]["maximum"]) == (1, 50)

        expand_schema = bundle.schemas["expand_entity"]
        assert expand_schema["properties"]["limit"]["default"] == DEFAULT_EXPAND_ENTITY_LIMIT
        assert (expand_schema["properties"]["limit"]["minimum"], expand_schema["properties"]["limit"]["maximum"]) == (
            1,
            50,
        )

        path_schema = bundle.schemas["find_path"]
        assert path_schema["properties"]["limit"]["default"] == DEFAULT_FIND_PATH_LIMIT
        assert (path_schema["properties"]["limit"]["minimum"], path_schema["properties"]["limit"]["maximum"]) == (1, 20)

        facts_schema = bundle.schemas["get_facts"]
        fact_ids_branch = facts_schema["properties"]["fact_ids"]["anyOf"][0]
        assert (fact_ids_branch["minItems"], fact_ids_branch["maxItems"]) == (1, 50)
        assert fact_ids_branch["uniqueItems"] is True
        assert fact_ids_branch["items"]["maxLength"] == MAX_ID_LENGTH

        chunk_schema = bundle.schemas["get_chunk_context"]
        assert (chunk_schema["properties"]["chunks"]["minItems"], chunk_schema["properties"]["chunks"]["maxItems"]) == (
            1,
            10,
        )
        assert chunk_schema["properties"]["neighbors"]["default"] == DEFAULT_CHUNK_NEIGHBORS
        assert (
            chunk_schema["properties"]["neighbors"]["minimum"],
            chunk_schema["properties"]["neighbors"]["maximum"],
        ) == (0, 2)
        chunk_ref_def = chunk_schema["$defs"]["ChunkRef"]
        assert chunk_ref_def["additionalProperties"] is False
        assert chunk_ref_def["required"] == ["document_id", "chunk_sequence_number"]
        assert (
            chunk_ref_def["properties"]["document_id"]["minLength"],
            chunk_ref_def["properties"]["document_id"]["maxLength"],
        ) == (
            1,
            MAX_ID_LENGTH,
        )
        assert chunk_ref_def["properties"]["chunk_sequence_number"]["minimum"] == 0

    def test_generated_item_schemas_match_spec_fields(self) -> None:
        fact_schema = TypeAdapter(GraphFact).json_schema()
        # The revision is internal: graph_fact_to_public_dict never returns it.
        assert set(fact_schema["properties"]) - {"source_revision"} == {
            "graph_id",
            "fact_id",
            "document_id",
            "statement",
            "predicate",
            "roles",
            "attributes_json",
            "anchor_kind",
            "anchor_id",
            "sources",
            "evidence",
        }
        evidence_schema = TypeAdapter(EvidenceEntry).json_schema()
        assert set(evidence_schema["properties"]) == {
            "document_id",
            "chunk_sequence_number",
            "quote",
            "quote_start",
            "quote_end",
            "source_refs",
            "pages",
            "source_text",
            "document_name",
            "document_location",
        }
        role_schema = TypeAdapter(FactRole).json_schema()
        assert set(role_schema["properties"]) == {"role", "entity_id"}
        chunk_item_schema = TypeAdapter(ChunkItem).json_schema()
        assert set(chunk_item_schema["properties"]) == {
            "document_id",
            "chunk_sequence_number",
            "seed",
            "facts",
            "entity_ids",
        }
        path_item_schema = TypeAdapter(PathItem).json_schema()
        assert set(path_item_schema["properties"]) == {"entity_ids", "steps"}
        step_schema = TypeAdapter(PathStep).json_schema()
        assert set(step_schema["properties"]) == {"from_entity_id", "from_role", "fact", "to_role", "to_entity_id"}
        entity_schema = TypeAdapter(EntityItem).json_schema()
        assert set(entity_schema["properties"]) == {"entity_id", "name", "entity_type", "matched_aliases", "sources"}


class TestStrictValidationBeforeStorage:
    @pytest.mark.parametrize(
        ("tool_name", "arguments"),
        [
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "limit": "5"}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "limit": True}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "limit": 2.0}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "limit": 0}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "limit": 51}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "   "}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "a" * (MAX_NAME_LENGTH + 1)}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "entity_type": ""}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "entity_type": "x" * (MAX_ID_LENGTH + 1)}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "cypher": RAW_CYPHER}),
            ("find_entities", {"graph_id": DEFAULT_GRAPH_ID, "name": "Acme", "library_id": "other"}),
            ("find_entities", {"graph_id": "   ", "name": "Acme"}),
            ("expand_entity", {"graph_id": DEFAULT_GRAPH_ID, "entity_id": "e1", "limit": "10"}),
            ("expand_entity", {"graph_id": DEFAULT_GRAPH_ID, "entity_id": "e1", "limit": 51}),
            ("expand_entity", {"graph_id": DEFAULT_GRAPH_ID, "entity_id": "e1", "relation": "   "}),
            ("expand_entity", {"graph_id": DEFAULT_GRAPH_ID, "entity_id": "e1", "extra": 1}),
            ("find_path", {"graph_id": DEFAULT_GRAPH_ID, "start_entity_id": "e1", "end_entity_id": "e1"}),
            ("find_path", {"graph_id": DEFAULT_GRAPH_ID, "start_entity_id": "e1", "end_entity_id": "e2", "limit": 21}),
            (
                "find_path",
                {"graph_id": DEFAULT_GRAPH_ID, "start_entity_id": "e1", "end_entity_id": "e2", "limit": False},
            ),
            (
                "find_path",
                {"graph_id": DEFAULT_GRAPH_ID, "start_entity_id": "e1", "end_entity_id": "e2", "caller": "x"},
            ),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID}),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID, "fact_ids": ["f1"], "document_id": "doc-a"}),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID, "fact_ids": []}),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID, "fact_ids": ["f1", "f1"]}),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID, "fact_ids": [f"f{i}" for i in range(51)]}),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID, "fact_ids": ("f1",)}),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID, "fact_ids": ["   "]}),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID, "document_id": "d" * (MAX_ID_LENGTH + 1)}),
            ("get_facts", {"graph_id": DEFAULT_GRAPH_ID, "document_id": "doc-a", "extra": True}),
            ("get_chunk_context", {"graph_id": DEFAULT_GRAPH_ID, "chunks": []}),
            (
                "get_chunk_context",
                {
                    "graph_id": DEFAULT_GRAPH_ID,
                    "chunks": [{"document_id": "doc-a", "chunk_sequence_number": i} for i in range(11)],
                },
            ),
            (
                "get_chunk_context",
                {
                    "graph_id": DEFAULT_GRAPH_ID,
                    "chunks": [{"document_id": "doc-a", "chunk_sequence_number": 0}],
                    "neighbors": -1,
                },
            ),
            (
                "get_chunk_context",
                {
                    "graph_id": DEFAULT_GRAPH_ID,
                    "chunks": [{"document_id": "doc-a", "chunk_sequence_number": 0}],
                    "neighbors": 3,
                },
            ),
            (
                "get_chunk_context",
                {
                    "graph_id": DEFAULT_GRAPH_ID,
                    "chunks": [{"document_id": "doc-a", "chunk_sequence_number": True}],
                },
            ),
            (
                "get_chunk_context",
                {
                    "graph_id": DEFAULT_GRAPH_ID,
                    "chunks": [{"document_id": "doc-a", "chunk_sequence_number": 0, "extra": "x"}],
                },
            ),
            (
                "get_chunk_context",
                {"graph_id": DEFAULT_GRAPH_ID, "chunks": [{"document_id": "doc-a"}]},
            ),
            (
                "get_chunk_context",
                {"graph_id": DEFAULT_GRAPH_ID, "chunks": [{"chunk_sequence_number": 0}]},
            ),
            (
                "get_chunk_context",
                {"graph_id": DEFAULT_GRAPH_ID, "chunks": [ChunkRef(document_id="doc-a", chunk_sequence_number=0)]},
            ),
            ("unknown_tool", {"graph_id": DEFAULT_GRAPH_ID, "cypher": RAW_CYPHER}),
            ("find_entities", "not-a-mapping"),
        ],
    )
    def test_invalid_arguments_return_safe_error_before_storage_access(
        self,
        tool_name: str,
        arguments: Any,
    ) -> None:
        bundle, port, verifier, resolved, budget = _make_harness()
        result = bundle.dispatch(tool_name=tool_name, arguments=arguments)
        assert isinstance(result, GraphToolError)
        assert result.error == "invalid_arguments"
        assert RAW_CYPHER not in result.message
        assert "unknown_tool" not in result.message
        if tool_name == "unknown_tool":
            assert result.tool is None
        _assert_no_storage_calls(port=port, verifier=verifier, resolved=resolved, budget=budget)

    def test_boundary_valid_inputs_and_defaults_reach_port(self) -> None:
        bundle, port, *_ = _make_harness()
        long_name = "a" * MAX_NAME_LENGTH
        long_id = "e" * MAX_ID_LENGTH
        bundle.find_entities(graph_id=DEFAULT_GRAPH_ID, name=long_name, entity_type=long_id)
        bundle.expand_entity(graph_id=DEFAULT_GRAPH_ID, entity_id=long_id)
        bundle.find_path(graph_id=DEFAULT_GRAPH_ID, start_entity_id="a", end_entity_id="b")
        bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, fact_ids=[f"f{i}" for i in range(50)])
        bundle.get_chunk_context(
            graph_id=DEFAULT_GRAPH_ID,
            chunks=[ChunkRef(document_id="doc-a", chunk_sequence_number=i) for i in range(10)],
        )

        assert [name for name, _ in port.calls] == [
            "find_entities",
            "expand_entity",
            "find_path",
            "get_facts",
            "get_chunk_context",
        ]
        assert port.calls[0][1]["limit"] == DEFAULT_FIND_ENTITIES_LIMIT
        assert port.calls[1][1]["limit"] == DEFAULT_EXPAND_ENTITY_LIMIT
        assert port.calls[2][1]["limit"] == DEFAULT_FIND_PATH_LIMIT
        assert port.calls[4][1]["neighbors"] == DEFAULT_CHUNK_NEIGHBORS

    def test_distinct_endpoints_and_selector_messages_are_explicit(self) -> None:
        bundle, port, verifier, resolved, budget = _make_harness()
        path_err = bundle.find_path(graph_id=DEFAULT_GRAPH_ID, start_entity_id="e1", end_entity_id="e1")
        assert isinstance(path_err, GraphToolError)
        assert path_err.message == "start_entity_id and end_entity_id must be distinct."

        both_err = bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, fact_ids=["f1"], document_id="doc-a")
        none_err = bundle.get_facts(graph_id=DEFAULT_GRAPH_ID)
        assert isinstance(both_err, GraphToolError)
        assert isinstance(none_err, GraphToolError)
        assert both_err.message == none_err.message == "Provide exactly one of fact_ids or document_id."
        _assert_no_storage_calls(port=port, verifier=verifier, resolved=resolved, budget=budget)


class TestHandleAndFailureHandling:
    def test_unknown_and_foreign_handles_return_identical_error(self) -> None:
        bundle, port, *_ = _make_harness()
        unknown = bundle.find_entities(graph_id="no-such-handle", name="Acme")
        foreign = bundle.find_entities(graph_id=OTHER_GRAPH_ID, name="Acme")
        assert unknown == foreign
        assert unknown == GraphToolError(
            error="unknown_graph",
            tool="find_entities",
            message="Graph handle is unavailable.",
        )
        assert port.calls == []

    def test_expired_deadline_stops_before_port_call(self) -> None:
        bundle, port, *_ = _make_harness(remaining_seconds=0.0)
        result = bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, document_id="doc-a")
        assert result == ReadEnvelope(items=(), incomplete=True, reasons=("deadline",))
        assert port.calls == []

    def test_port_timeout_and_runtime_errors_are_sanitized(self, caplog: pytest.LogCaptureFixture) -> None:
        bundle, port, *_ = _make_harness()
        port.errors["find_entities"] = TimeoutError(DRIVER_ERR)
        port.errors["expand_entity"] = RuntimeError(DRIVER_ERR)

        with caplog.at_level(logging.WARNING):
            timeout_result = bundle.find_entities(graph_id=DEFAULT_GRAPH_ID, name="Acme")
            runtime_result = bundle.expand_entity(graph_id=DEFAULT_GRAPH_ID, entity_id="entity-secret")

        assert timeout_result == ReadEnvelope(items=(), incomplete=True, reasons=("deadline",))
        assert runtime_result == ReadEnvelope(items=(), incomplete=True, reasons=("unavailable",))
        assert DRIVER_ERR not in caplog.text
        assert "entity-secret" not in caplog.text

    def test_dispatch_passes_over_returned_envelope_through_unchanged(self) -> None:
        bundle, port, *_ = _make_harness()
        over_cap_items = tuple(_make_entity(f"e-{index:02d}") for index in range(51))
        envelope = ReadEnvelope(items=over_cap_items, incomplete=False)
        port.responses["find_entities"] = envelope

        result = bundle.find_entities(graph_id=DEFAULT_GRAPH_ID, name="Acme", limit=50)
        assert result is envelope


class TestGetFactsDispatch:
    def test_fact_ids_and_document_id_selectors_dispatch_tagged_choices(self) -> None:
        bundle, port, *_ = _make_harness()
        doc_fact = make_fact(
            fact_id="fact-doc", document_id="doc-a", roles=(), anchor_kind="document", anchor_id="doc-a"
        )
        port.responses["get_facts"] = ReadEnvelope(items=(doc_fact,), incomplete=False)

        by_ids = bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, fact_ids=["fact-doc", "fact-2"])
        by_doc = bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, document_id="doc-a")

        assert port.calls[0][1]["selector"] == FactIds(("fact-doc", "fact-2"))
        assert port.calls[1][1]["selector"] == DocumentId("doc-a")
        assert by_ids == ReadEnvelope(items=(doc_fact,), incomplete=False)
        assert by_doc == ReadEnvelope(items=(doc_fact,), incomplete=False)

    def test_hidden_and_missing_document_share_generic_unavailable(self) -> None:
        bundle, port, *_ = _make_harness()
        unavailable: ReadEnvelope[GraphFact] = ReadEnvelope(items=(), incomplete=True, reasons=("unavailable",))
        port.responses["get_facts"] = unavailable

        hidden = bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, document_id="doc-hidden")
        missing = bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, document_id="doc-missing")
        assert hidden == missing == unavailable

    def test_mixed_fact_batch_and_capped_document_pass_through(self) -> None:
        bundle, port, *_ = _make_harness()
        visible = make_fact(fact_id="fact-visible")
        mixed = ReadEnvelope(items=(visible,), incomplete=True, reasons=("unavailable",))
        port.responses["get_facts"] = mixed
        assert bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, fact_ids=["fact-visible", "fact-hidden"]) == mixed

        capped = ReadEnvelope(items=(visible,), incomplete=True, reasons=("result_limit",))
        port.responses["get_facts"] = capped
        assert bundle.get_facts(graph_id=DEFAULT_GRAPH_ID, document_id="doc-a") == capped


class TestGetChunkContextDispatch:
    def test_single_chunk_and_projected_entity_id_round_trip(self) -> None:
        bundle, port, *_ = _make_harness()
        entity_a = canonical_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, first_member=MEMBER_A)
        entity_b = canonical_entity_id(namespace=DEFAULT_NAMESPACE, name_key=DEFAULT_NAME_KEY, first_member=MEMBER_B)
        fact_one = make_fact(fact_id="fact-1")
        fact_two = make_fact(fact_id="fact-2")
        item = ChunkItem(
            document_id="doc-a",
            chunk_sequence_number=0,
            seed=True,
            facts=(fact_one, fact_two),
            entity_ids=tuple(sorted((entity_a, entity_b))),
        )
        port.responses["get_chunk_context"] = ReadEnvelope(items=(item,), incomplete=False)

        result = bundle.dispatch(
            tool_name="get_chunk_context",
            arguments={
                "graph_id": DEFAULT_GRAPH_ID,
                "chunks": [{"document_id": "doc-a", "chunk_sequence_number": 0}],
                "neighbors": 0,
            },
        )
        assert result == ReadEnvelope(items=(item,), incomplete=False)
        assert port.calls[0][1]["chunks"] == (ChunkRef(document_id="doc-a", chunk_sequence_number=0),)

        # Returned projected entity IDs must pass expand_entity and find_path validation.
        returned_ids = item.entity_ids
        expand_res = bundle.expand_entity(graph_id=DEFAULT_GRAPH_ID, entity_id=returned_ids[0])
        path_res = bundle.find_path(
            graph_id=DEFAULT_GRAPH_ID,
            start_entity_id=returned_ids[0],
            end_entity_id=returned_ids[1],
        )
        assert not isinstance(expand_res, GraphToolError)
        assert not isinstance(path_res, GraphToolError)
        assert port.calls[1][1]["entity_id"] == EntityId(returned_ids[0])
        assert port.calls[2][1]["start_entity_id"] == EntityId(returned_ids[0])
        assert port.calls[2][1]["end_entity_id"] == EntityId(returned_ids[1])

    def test_neighbour_walk_and_repeated_seeds_forward_intact(self) -> None:
        bundle, port, *_ = _make_harness()
        seed_fact = make_fact(fact_id="fact-seed", chunk_sequence_number=5)
        neighbor_item = ChunkItem(
            document_id="doc-a",
            chunk_sequence_number=3,
            seed=False,
            facts=(make_fact(fact_id="fact-n", chunk_sequence_number=3),),
            entity_ids=(),
        )
        seed_item = ChunkItem(
            document_id="doc-a",
            chunk_sequence_number=5,
            seed=True,
            facts=(seed_fact,),
            entity_ids=(),
        )
        port.responses["get_chunk_context"] = ReadEnvelope(items=(neighbor_item, seed_item), incomplete=False)

        ref = {"document_id": "doc-a", "chunk_sequence_number": 5}
        result = bundle.dispatch(
            tool_name="get_chunk_context",
            arguments={"graph_id": DEFAULT_GRAPH_ID, "chunks": [ref, ref], "neighbors": 2},
        )
        assert result == ReadEnvelope(items=(neighbor_item, seed_item), incomplete=False)
        assert port.calls[0][1]["neighbors"] == 2
        assert len(port.calls[0][1]["chunks"]) == 2

    def test_document_edge_lexical_only_revision_change_hidden_unknown_mixed_and_deadline(self) -> None:
        bundle, port, *_ = _make_harness()
        edge_item = ChunkItem(
            document_id="doc-a",
            chunk_sequence_number=0,
            seed=True,
            facts=(make_fact(fact_id="fact-edge"),),
            entity_ids=(),
        )
        scenarios = [
            ReadEnvelope(items=(edge_item,), incomplete=False),
            ReadEnvelope(items=(), incomplete=False),
            ReadEnvelope(items=(edge_item,), incomplete=True, reasons=("source_unavailable",)),
            ReadEnvelope(items=(), incomplete=True, reasons=("unavailable",)),
            ReadEnvelope(items=(edge_item,), incomplete=True, reasons=("unavailable",)),
            ReadEnvelope(items=(edge_item,), incomplete=True, reasons=("deadline",)),
        ]
        for expected in scenarios:
            port.responses["get_chunk_context"] = expected
            result = bundle.get_chunk_context(
                graph_id=DEFAULT_GRAPH_ID,
                chunks=[ChunkRef(document_id="doc-a", chunk_sequence_number=0)],
                neighbors=2,
            )
            assert result == expected

    def test_hidden_and_unknown_chunk_refs_share_generic_unavailable(self) -> None:
        bundle, port, *_ = _make_harness()
        unavailable: ReadEnvelope[ChunkItem] = ReadEnvelope(items=(), incomplete=True, reasons=("unavailable",))
        port.responses["get_chunk_context"] = unavailable

        hidden = bundle.get_chunk_context(
            graph_id=DEFAULT_GRAPH_ID,
            chunks=[ChunkRef(document_id="doc-hidden", chunk_sequence_number=0)],
        )
        unknown = bundle.get_chunk_context(
            graph_id=DEFAULT_GRAPH_ID,
            chunks=[ChunkRef(document_id="doc-never-stored", chunk_sequence_number=99)],
        )
        assert hidden == unknown == unavailable

    def test_first_chunk_51_facts_over_cap_envelope_passes_through(self) -> None:
        bundle, port, *_ = _make_harness()
        ref, facts = first_chunk_51_facts_fixture()
        item = ChunkItem(
            document_id=ref.document_id,
            chunk_sequence_number=ref.chunk_sequence_number,
            seed=True,
            facts=facts[:50],
            entity_ids=(),
        )
        expected = ReadEnvelope(items=(item,), incomplete=True, reasons=("result_limit",))
        port.responses["get_chunk_context"] = expected

        result = bundle.get_chunk_context(graph_id=DEFAULT_GRAPH_ID, chunks=[ref])
        assert result == expected
        assert isinstance(result, ReadEnvelope)
        assert len(result.items[0].facts) == 50
        assert facts[50].fact_id not in {fact.fact_id for fact in result.items[0].facts}
