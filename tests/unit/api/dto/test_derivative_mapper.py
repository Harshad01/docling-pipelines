# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Derivative mapper tests, including redaction with canary secrets."""

import json
from datetime import UTC, datetime

from docpipe.api.dto.derivative_mapper import DerivativeMapper
from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    DerivativeConflict,
    DocumentSetDerivative,
    GraphExtractionSpec,
    GraphResolutionEmbeddingSpec,
    GraphResolutionSpec,
    GraphStoreDerivative,
)
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard

_CANARIES = (
    "bolt://canary-host.internal:7687",
    "canary-user",
    "canary-password",
    "canary-token",
    "canary-api-key",
    "canary-database",
    "/canary/storage/path",
    "canary_embedding_provider_config",
)


def _graph_store(*, embedding: GraphResolutionEmbeddingSpec | None = None) -> GraphStoreDerivative:
    return GraphStoreDerivative(
        backend="neo4j",
        connection="analytics",
        namespace="contracts",
        extraction=GraphExtractionSpec(provider="watsonx", model_id="granite", sources=["open_llm", "structure"]),
        resolution=GraphResolutionSpec(strategy="contextual", merge_above=0.92, embedding=embedding),
    )


class TestToResponse:
    def test_maps_every_field_of_a_graph_derivative(self):
        embedding = GraphResolutionEmbeddingSpec(provider="watsonx", model_id="ibm/slate-125m-english-rtrvr")
        updated_at = datetime(2026, 1, 2, tzinfo=UTC)
        derivative = DocumentSetDerivative(
            document_set_id="set-1",
            updated_at=updated_at,
            graph_stores=[_graph_store(embedding=embedding)],
            acl_state=AclState.PROTECTED,
            acl_protected=True,
            purpose="Contracts",
            summary="All contracts",
            language="en",
            conflicts=[DerivativeConflict(provider="neo4j", kind="resolution_threshold")],
        )

        response = DerivativeMapper.to_response(derivative=derivative)

        assert response.model_dump() == {
            "document_set_id": "set-1",
            "updated_at": updated_at,
            "vector_stores": [],
            "graph_stores": [
                {
                    "backend": "neo4j",
                    "connection": "analytics",
                    "namespace": "contracts",
                    "extraction": {"provider": "watsonx", "model_id": "granite", "sources": ["open_llm", "structure"]},
                    "resolution": {
                        "strategy": "contextual",
                        "merge_above": 0.92,
                        "embedding": {"provider": "watsonx", "model_id": "ibm/slate-125m-english-rtrvr"},
                    },
                    "retrievable": True,
                }
            ],
            "acl_state": "protected",
            "acl_protected": True,
            "purpose": "Contracts",
            "summary": "All contracts",
            "language": "en",
            "conflicts": [{"provider": "neo4j", "kind": "resolution_threshold"}],
        }

    def test_lexical_graph_keeps_null_extraction_embedding_and_connection(self):
        store = GraphStoreDerivative(
            backend="file",
            namespace="kb",
            resolution=GraphResolutionSpec(strategy="contextual", merge_above=0.88),
        )

        (graph,) = DerivativeMapper.to_response(derivative=DocumentSetDerivative(graph_stores=[store])).graph_stores

        assert (graph.connection, graph.extraction, graph.resolution.embedding) == (None, None, None)

    def test_vector_store_fields_are_mapped(self):
        card = DataCard.from_dict(
            data={
                "flows": [
                    {
                        "details": {
                            "id": "f1",
                            "jobs": [
                                {
                                    "id": "j1",
                                    "runs": [
                                        {
                                            "executed_at": "2026-01-01T00:00:00Z",
                                            "operators": [
                                                {
                                                    "type": "embeddings",
                                                    "node_id": "e",
                                                    "embeddings": [
                                                        {
                                                            "type": "dense",
                                                            "provider": "watsonx",
                                                            "model_id": "m",
                                                            "feature": "embeddings",
                                                            "dimension_size": 768,
                                                        }
                                                    ],
                                                },
                                                {
                                                    "type": "vectordb",
                                                    "node_id": "v",
                                                    "derivative_store": {"name": "opensearch", "path": "docs"},
                                                },
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    }
                ]
            }
        )

        response = DerivativeMapper.to_response(derivative=DerivativeResolution.resolve(card=card))

        (vector,) = response.vector_stores
        assert (vector.provider, vector.path, vector.connection) == ("opensearch", "docs", None)
        assert vector.embedding is not None
        assert (vector.embedding.model_id, vector.embedding.dimension_size) == ("m", 768)
        assert vector.correlatable is True


class TestRedaction:
    @staticmethod
    def _card_with_canaries() -> DataCard:
        """A stored card whose graph entries carry secret-looking values in keys the model must not read."""
        graph_store = {
            "type": "graph_store",
            "node_id": "graph",
            "derivative_store": {
                "name": "neo4j",
                "path": "contracts",
                "connection": "analytics",
                "retrievable": True,
                "resolution": {
                    "strategy": "contextual",
                    "merge_above": 0.9,
                    "embedding": {"provider": "watsonx", "model_id": "slate", "api_key": "canary-api-key"},
                },
                "uri": "bolt://canary-host.internal:7687",
                "username": "canary-user",
                "password": "canary-password",  # pragma: allowlist secret
                "token": "canary-token",
                "database": "canary-database",
                "storage_path": "/canary/storage/path",
                "embedding_provider_config": {"canary_embedding_provider_config": "canary-api-key"},
            },
        }
        run = {"id": "r1", "executed_at": "2026-01-01T00:00:00Z", "operators": [graph_store]}
        flow = {"details": {"id": "f1", "jobs": [{"id": "j1", "runs": [run]}]}}
        return DataCard.from_dict(data={"propagate_source_acls": False, "flows": [flow]})

    def test_no_canary_value_reaches_the_response(self):
        derivative = DerivativeResolution.resolve(card=self._card_with_canaries())

        payload = DerivativeMapper.to_response(derivative=derivative).model_dump_json()

        assert '"namespace":"contracts"' in payload
        for canary in _CANARIES:
            assert canary not in payload

    def test_graph_store_exposes_only_allowlisted_keys(self):
        derivative = DerivativeResolution.resolve(card=self._card_with_canaries())

        graph = json.loads(DerivativeMapper.to_response(derivative=derivative).model_dump_json())["graph_stores"][0]

        assert set(graph) == {"backend", "connection", "namespace", "extraction", "resolution", "retrievable"}
        assert set(graph["resolution"]) == {"strategy", "merge_above", "embedding"}
        assert set(graph["resolution"]["embedding"]) == {"provider", "model_id"}
