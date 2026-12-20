# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Derivative response DTO tests."""

import pytest
from pydantic import ValidationError

from docpipe.api.dto.derivative_dto import (
    DerivativeConflictResponse,
    DocumentSetDerivativesResponse,
    GraphResolutionResponse,
    GraphStoreResponse,
)


def _graph_store(**overrides) -> dict:
    store = {
        "backend": "neo4j",
        "connection": None,
        "namespace": "kb",
        "extraction": None,
        "resolution": {"strategy": "contextual", "merge_above": 0.88, "embedding": None},
        "retrievable": True,
    }
    return {**store, **overrides}


class TestDocumentSetDerivativesResponse:
    def test_vector_and_graph_stores_are_top_level_siblings(self):
        response = DocumentSetDerivativesResponse.model_validate(
            {"acl_state": "unprotected", "acl_protected": False, "graph_stores": [_graph_store()]}
        )

        dumped = response.model_dump()

        assert dumped["vector_stores"] == []
        assert [store["namespace"] for store in dumped["graph_stores"]] == ["kb"]
        assert "derivative_stores" not in dumped

    def test_lists_default_to_empty(self):
        response = DocumentSetDerivativesResponse.model_validate({"acl_state": "unknown", "acl_protected": True})

        assert (response.vector_stores, response.graph_stores, response.conflicts) == ([], [], [])

    def test_unknown_acl_state_is_rejected(self):
        with pytest.raises(ValidationError):
            DocumentSetDerivativesResponse.model_validate({"acl_state": "open", "acl_protected": False})


class TestGraphStoreResponse:
    def test_connection_and_extraction_default_to_null(self):
        store = GraphStoreResponse.model_validate(
            {key: value for key, value in _graph_store().items() if key not in ("connection", "extraction")}
        )

        assert (store.connection, store.extraction) == (None, None)

    @pytest.mark.parametrize("merge_above", [-0.1, 1.1])
    def test_merge_threshold_outside_zero_to_one_is_rejected(self, merge_above):
        with pytest.raises(ValidationError):
            GraphResolutionResponse.model_validate({"strategy": "contextual", "merge_above": merge_above})

    def test_only_the_contextual_strategy_is_accepted(self):
        with pytest.raises(ValidationError):
            GraphResolutionResponse.model_validate({"strategy": "exact", "merge_above": 0.5})


class TestDerivativeConflictResponse:
    @pytest.mark.parametrize(
        "kind", ["resolution_threshold", "extraction_model", "ambiguous_library_target", "embedding_model"]
    )
    def test_known_kinds_are_accepted(self, kind):
        assert DerivativeConflictResponse(provider="neo4j", kind=kind).kind == kind

    def test_unknown_kind_is_rejected(self):
        with pytest.raises(ValidationError):
            DerivativeConflictResponse.model_validate({"provider": "neo4j", "kind": "other"})
