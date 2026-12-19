# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Load and serialize tests for the graph fields of the data card."""

import json
from copy import deepcopy
from typing import Any

import pyarrow as pa
import pytest
from pydantic import ValidationError

from docpipe.api.dto.data_card_dto import DataCardGraphResolutionResponse
from docpipe.api.dto.mappers.data_card_mapper import DataCardMapper
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardExtractionDetails,
    DataCardGraphEmbedding,
    DataCardGraphResolution,
    DataCardOperator,
)
from docpipe.core.operators.document_sets.data_card_run_builder import DataCardRunBuilder

GRAPH_STORE_ENTRY: dict[str, Any] = {
    "type": "graph_store",
    "node_id": "graph",
    "name": "Graph",
    "sources": [],
    "embeddings": [],
    "chunk_details": None,
    "derivative_store": {
        "name": "neo4j",
        "path": "contracts",
        "connection": "neo4j-analytics",
        "add_sparse_vector": None,
        "feature_mappings": None,
        "resolution": {
            "strategy": "contextual",
            "merge_above": 0.92,
            "embedding": {"provider": "watsonx", "model_id": "ibm/slate-125m-english-rtrvr"},
        },
        "retrievable": True,
        "producing_extraction_node_ids": ["kg"],
    },
    "extraction": None,
}

KG_EXTRACT_ENTRY: dict[str, Any] = {
    "type": "kg_extract",
    "node_id": "kg",
    "name": "Extract",
    "sources": [],
    "embeddings": [],
    "chunk_details": None,
    "derivative_store": None,
    "extraction": {"provider": "watsonx", "model_id": "ibm/granite-13b-chat-v2", "sources": ["open_llm", "structure"]},
}


def _card_dict(*operators: dict[str, Any]) -> dict[str, Any]:
    return {
        "purpose": None,
        "summary": None,
        "curator": None,
        "language": None,
        "collection_criteria": None,
        "propagate_source_acls": False,
        "flows": [
            {
                "type": "docpipe_flow",
                "details": {
                    "id": "flow-1",
                    "name": "graph-flow",
                    "jobs": [
                        {
                            "id": "job-1",
                            "name": None,
                            "documents": None,
                            "runs": [
                                {
                                    "id": "run-1",
                                    "executed_at": "2026-01-01T00:00:00Z",
                                    "duration": 1,
                                    "operators": [deepcopy(operator) for operator in operators],
                                }
                            ],
                        }
                    ],
                },
            }
        ],
    }


def _operators(*, card: DataCard) -> list[DataCardOperator]:
    return card.flows[0].details.jobs[0].runs[0].operators


class TestGraphDataclasses:
    def test_dataclass_defaults_describe_a_store_without_graph_details(self) -> None:
        store = DataCardDerivativeStore()

        assert (store.connection, store.resolution, store.retrievable) == (None, None, None)
        assert store.producing_extraction_node_ids == []
        assert DataCardOperator().extraction is None

    def test_dataclass_resolution_strategy_is_contextual(self) -> None:
        resolution = DataCardGraphResolution(merge_above=0.88)

        assert (resolution.strategy, resolution.embedding) == ("contextual", None)

    def test_dataclass_lists_are_not_shared_between_instances(self) -> None:
        first, second = DataCardDerivativeStore(), DataCardExtractionDetails()
        first.producing_extraction_node_ids.append("kg")

        assert DataCardDerivativeStore().producing_extraction_node_ids == []
        assert second.sources == DataCardExtractionDetails().sources == []

    def test_dataclass_embedding_serializes_provider_and_model(self) -> None:
        embedding = DataCardGraphEmbedding(provider="watsonx", model_id="m")

        assert embedding.to_dict() == {"provider": "watsonx", "model_id": "m"}
        assert DataCardGraphEmbedding.from_dict(data=embedding.to_dict()) == embedding


class TestRoundTrip:
    def test_graph_and_extraction_fields_survive(self) -> None:
        data = _card_dict(KG_EXTRACT_ENTRY, GRAPH_STORE_ENTRY)

        card = DataCard.from_dict(data=data)
        kg_entry, graph_entry = _operators(card=card)

        assert graph_entry.derivative_store.resolution.merge_above == 0.92
        assert graph_entry.derivative_store.resolution.embedding.model_id == "ibm/slate-125m-english-rtrvr"
        assert graph_entry.derivative_store.producing_extraction_node_ids == ["kg"]
        assert kg_entry.extraction.sources == ["open_llm", "structure"]
        assert card.to_dict() == data

    def test_survives_a_json_round_trip(self) -> None:
        data = _card_dict(KG_EXTRACT_ENTRY, GRAPH_STORE_ENTRY)

        assert DataCard.from_dict(data=json.loads(json.dumps(data))).to_dict() == data

    def test_null_connection_stays_null_and_is_not_default(self) -> None:
        entry = deepcopy(GRAPH_STORE_ENTRY)
        entry["derivative_store"]["connection"] = None

        stored = DataCard.from_dict(data=_card_dict(entry)).to_dict()

        assert _operators(card=DataCard.from_dict(data=stored))[0].derivative_store.connection is None

    def test_card_without_graph_fields_loads_with_nulls_and_empty_lists(self) -> None:
        entry = deepcopy(GRAPH_STORE_ENTRY)
        for key in ("resolution", "retrievable", "producing_extraction_node_ids"):
            del entry["derivative_store"][key]
        del entry["extraction"]

        store = _operators(card=DataCard.from_dict(data=_card_dict(entry)))[0]

        assert store.extraction is None
        assert store.derivative_store.resolution is None
        assert store.derivative_store.retrievable is None
        assert store.derivative_store.producing_extraction_node_ids == []
        assert store.derivative_store.connection == "neo4j-analytics"

    def test_vector_only_entry_gains_null_graph_keys_when_serialized(self) -> None:
        entry = {"type": "vectordb", "derivative_store": {"name": "opensearch", "path": "idx", "connection": None}}

        stored = DataCard.from_dict(data=_card_dict(entry)).to_dict()

        operator = stored["flows"][0]["details"]["jobs"][0]["runs"][0]["operators"][0]
        assert operator["extraction"] is None
        assert (operator["derivative_store"]["resolution"], operator["derivative_store"]["retrievable"]) == (None, None)
        assert operator["derivative_store"]["producing_extraction_node_ids"] == []

    def test_unknown_keys_are_dropped_while_graph_fields_survive(self) -> None:
        graph = deepcopy(GRAPH_STORE_ENTRY)
        graph["derivative_store"]["storage_path"] = "/secret/kg.db"
        graph["derivative_store"]["resolution"]["internal"] = "x"
        graph["derivative_store"]["resolution"]["embedding"]["embedding_provider_config"] = {"api_key": "x"}
        extract = deepcopy(KG_EXTRACT_ENTRY)
        extract["extraction"]["api_key"] = "x"
        extract["undocumented"] = "x"

        stored = DataCard.from_dict(data=_card_dict(extract, graph)).to_dict()

        assert stored == _card_dict(KG_EXTRACT_ENTRY, GRAPH_STORE_ENTRY)
        assert "secret" not in json.dumps(stored)

    def test_malformed_graph_values_load_leniently(self) -> None:
        entry = deepcopy(GRAPH_STORE_ENTRY)
        entry["derivative_store"]["resolution"] = {"strategy": "contextual", "merge_above": "high"}
        entry["derivative_store"]["retrievable"] = "yes"
        entry["derivative_store"]["producing_extraction_node_ids"] = ["kg", 7]
        entry["extraction"] = "not-a-dict"

        operator = _operators(card=DataCard.from_dict(data=_card_dict(entry)))[0]

        assert operator.derivative_store.resolution is None
        assert operator.derivative_store.retrievable is None
        assert operator.derivative_store.producing_extraction_node_ids == ["kg"]
        assert operator.extraction is None

    @pytest.mark.parametrize("value", [0, 0.0, 1, 1.0, 0.5])
    def test_resolution_loads_a_threshold_from_zero_to_one_inclusive(self, value: float) -> None:
        resolution = DataCardGraphResolution.from_dict(data={"merge_above": value})

        assert resolution is not None
        assert resolution.merge_above == value

    @pytest.mark.parametrize(
        "value",
        [
            None,
            True,
            False,
            "0.9",
            float("nan"),
            float("inf"),
            float("-inf"),
            -0.1,
            1.1,
            pytest.param(10**400, id="huge-int"),
            pytest.param(-(10**400), id="negative-huge-int"),
        ],
    )
    def test_resolution_with_an_invalid_threshold_is_dropped_without_raising(self, value: Any) -> None:
        assert DataCardGraphResolution.from_dict(data={"merge_above": value}) is None

    def test_card_with_an_overflowing_threshold_still_loads_its_other_entries(self) -> None:
        entry = deepcopy(GRAPH_STORE_ENTRY)
        entry["derivative_store"]["resolution"]["merge_above"] = 10**400

        card = DataCard.from_dict(data=_card_dict(KG_EXTRACT_ENTRY, entry))

        kg_entry, graph_entry = _operators(card=card)
        assert kg_entry.extraction is not None
        assert graph_entry.derivative_store.resolution is None
        assert graph_entry.derivative_store.name == "neo4j"

    def test_resolution_with_an_unsupported_strategy_is_dropped_on_load(self) -> None:
        entry = deepcopy(GRAPH_STORE_ENTRY)
        entry["derivative_store"]["resolution"]["strategy"] = "exact"

        operator = _operators(card=DataCard.from_dict(data=_card_dict(entry)))[0]

        assert operator.derivative_store.resolution is None
        assert "exact" not in json.dumps(DataCard.from_dict(data=_card_dict(entry)).to_dict())

    def test_resolution_without_a_strategy_loads_as_contextual(self) -> None:
        resolution = DataCardGraphResolution.from_dict(data={"merge_above": 0.9})

        assert resolution is not None
        assert resolution.strategy == "contextual"

    def test_response_rejects_an_unsupported_strategy(self) -> None:
        with pytest.raises(ValidationError):
            DataCardGraphResolutionResponse(strategy="exact", merge_above=0.9)

    def test_resolution_keeps_an_integer_threshold_as_a_float(self) -> None:
        resolution = DataCardGraphResolution.from_dict(data={"merge_above": 1})

        assert resolution is not None
        assert isinstance(resolution.merge_above, float)
        assert resolution.strategy == "contextual"


class TestResponse:
    def test_data_card_response_preserves_graph_and_extraction_fields(self) -> None:
        card = DataCard.from_dict(data=_card_dict(KG_EXTRACT_ENTRY, GRAPH_STORE_ENTRY))

        response = DataCardMapper.to_response(card=card, flow_names={})

        assert response.model_dump() == card.to_dict()
        kg_entry, graph_entry = response.flows[0].details.jobs[0].runs[0].operators
        assert graph_entry.derivative_store.resolution.embedding.provider == "watsonx"
        assert graph_entry.derivative_store.producing_extraction_node_ids == ["kg"]
        assert kg_entry.extraction.model_id == "ibm/granite-13b-chat-v2"

    def test_response_for_a_card_without_graph_fields_has_empty_defaults(self) -> None:
        card = DataCard.from_dict(data=_card_dict({"type": "chunker"}))

        operator = DataCardMapper.to_response(card=card, flow_names={}).flows[0].details.jobs[0].runs[0].operators[0]

        assert operator.extraction is None


class TestBuiltCard:
    @staticmethod
    def _built_card(*, store_config: dict[str, Any]) -> dict[str, Any]:
        def node(*, node_id: str, operator: str, parents: tuple[str, ...], config: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": node_id,
                "name": node_id,
                "operator": operator,
                "config": config,
                "input_edges": [{"node_id_ref": parent} for parent in parents],
            }

        dag = [
            node(
                node_id="kg",
                operator="kg_extract",
                parents=(),
                config={"provider": "vault://secrets/provider", "model_name": "m"},
            ),
            node(node_id="graph", operator="graph_store", parents=("kg",), config=store_config),
            node(node_id="docs", operator="document_set", parents=("graph",), config={}),
        ]
        config = {"id": "docs", "job_id": "job-1", "job_run_id": "run-1", "flow_definition": {"name": "f", "dag": dag}}
        facts = pa.array([[{"sources": ["structure"]}]], type=pa.list_(pa.struct([("sources", pa.list_(pa.string()))])))
        record = DataCardRunBuilder.build(
            config=config, table=pa.table({"id": ["a"], "kg_facts": facts}), start_time=None
        )
        return {"run": record.run.to_dict()}

    def test_vault_reference_in_embedding_provider_never_reaches_the_card(self) -> None:
        built = self._built_card(
            store_config={"embedding_provider": "vault://secrets/embedder", "embedding_model": "m", "namespace": "ns"}
        )

        graph = next(op for op in built["run"]["operators"] if op["type"] == "graph_store")
        assert graph["derivative_store"]["resolution"]["embedding"] == {"provider": None, "model_id": "m"}
        assert "vault://" not in json.dumps(built)

    def test_vault_reference_in_embedding_provider_without_a_model_never_reaches_the_card(self) -> None:
        built = self._built_card(store_config={"embedding_provider": "vault://secrets/embedder", "namespace": "ns"})

        graph = next(op for op in built["run"]["operators"] if op["type"] == "graph_store")
        assert graph["derivative_store"]["resolution"]["embedding"] == {"provider": None, "model_id": None}
        assert "secrets/embedder" not in json.dumps(built)

    def test_built_entries_survive_a_load_and_serialize_round_trip(self) -> None:
        built = self._built_card(store_config={"namespace": "ns", "connection": "graph-prod"})
        card_dict = _card_dict(*built["run"]["operators"])

        assert DataCard.from_dict(data=card_dict).to_dict() == card_dict
        kg_entry = next(op for op in built["run"]["operators"] if op["type"] == "kg_extract")
        assert kg_entry["extraction"] == {"provider": None, "model_id": "m", "sources": ["structure"]}
