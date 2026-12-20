# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Route tests for GET /document-sets/{id}/derivatives.

The route runs over the production derivative resolver, data card service and document set service on a DuckDB
repository in tmp_path. Only the library service and the data store are stubs, because this route never reads them.
"""

import json
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api.auth.dependencies import get_current_user, require_session
from docpipe.api.auth.models import User
from docpipe.api.auth.roles import Role
from docpipe.api.dependencies import get_derivative_resolver, get_document_set_service
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.routes.document_sets import document_sets_router
from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory
from docpipe.core.assets.derivatives.adapters.data_card_source_adapter import DataCardSourceAdapter
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure import DocpipeConfigLoader

_UNKNOWN_ID = "550e8400-e29b-41d4-a716-446655440999"

# Keys the card model does not know carry secret-looking values, as a hand-edited or newer card could.
_CANARIES = ("canary-password", "bolt://canary-host:7687", "/canary/path", "canary-database", "canary-api-key")


def _run(*operators: dict[str, Any]) -> dict[str, Any]:
    run = {"id": "run-1", "executed_at": "2026-04-01T11:00:00Z", "operators": list(operators)}
    return {"details": {"id": "f1", "jobs": [{"id": "j1", "runs": [run]}]}}


_GRAPH_CARD: dict[str, Any] = {
    "propagate_source_acls": True,
    "purpose": "Contracts",
    "flows": [
        _run(
            {
                "type": "kg_extract",
                "node_id": "extract",
                "extraction": {"provider": "watsonx", "model_id": "granite", "sources": ["structure"]},
            },
            {
                "type": "graph_store",
                "node_id": "graph",
                "derivative_store": {
                    "name": "neo4j",
                    "path": "contracts",
                    "connection": "analytics",
                    "retrievable": True,
                    "producing_extraction_node_ids": ["extract"],
                    "resolution": {
                        "strategy": "contextual",
                        "merge_above": 0.9,
                        "embedding": {"provider": "watsonx", "model_id": "slate"},
                    },
                    "uri": "bolt://canary-host:7687",
                    "password": "canary-password",  # pragma: allowlist secret
                    "database": "canary-database",
                    "storage_path": "/canary/path",
                    "embedding_provider_config": {"api_key": "canary-api-key"},  # pragma: allowlist secret
                },
            },
        )
    ],
}

_VECTOR_CARD: dict[str, Any] = {
    "propagate_source_acls": False,
    "flows": [
        _run({"type": "vectordb", "node_id": "index", "derivative_store": {"name": "opensearch", "path": "docs"}})
    ],
}


@pytest.fixture(autouse=True)
def _reset_config():
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


@pytest.fixture
def repository(tmp_path):
    return AssetRepositoryFactory.create_repository(
        asset_type=DocumentSet,
        config_override={OperatorConstants.DocumentSet.DATABASE_PATH: str(tmp_path / "sets.duckdb")},
    )


@pytest.fixture
def current_user() -> dict[str, User]:
    return {"user": User(username="alice", roles=[Role.VIEWER])}


@pytest.fixture
def client(repository, current_user) -> TestClient:
    document_set_service = DocumentSetService(
        metadata_repository=repository, data_store=Mock(), attachment_repository=Mock(get=Mock(return_value=None))
    )
    source = DataCardSourceAdapter(
        data_card_service=DataCardService(repository=repository),
        document_set_service=document_set_service,
        document_library_service=Mock(),
    )
    app = FastAPI()
    app.include_router(document_sets_router, dependencies=[Depends(require_session)])
    app.add_exception_handler(DocpipeException, docpipe_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, generic_exception_handler)
    app.dependency_overrides[get_document_set_service] = lambda: document_set_service
    app.dependency_overrides[get_derivative_resolver] = lambda: DerivativeQueryService(source=source)
    app.dependency_overrides[get_current_user] = lambda: current_user["user"]
    return TestClient(app, raise_server_exceptions=False)


def _create_set(*, repository, card: dict[str, Any] | None = None) -> str:
    document_set = DocumentSet(name="Support", storage_backend="duckdb")
    if card is not None:
        document_set.data_card = DataCard.from_dict(data=card)
    return str(repository.save(asset=document_set).asset_id)


def _url(document_set_id: str) -> str:
    return f"/document-sets/{document_set_id}/derivatives"


class TestGetDerivatives:
    def test_graph_store_is_returned_as_a_sibling_of_vector_stores(self, client, repository):
        document_set_id = _create_set(repository=repository, card=_GRAPH_CARD)

        response = client.get(_url(document_set_id))

        assert response.status_code == 200
        body = response.json()
        assert body["document_set_id"] == document_set_id
        assert (body["acl_state"], body["acl_protected"], body["purpose"]) == ("protected", True, "Contracts")
        assert body["vector_stores"] == []
        assert "derivative_stores" not in body
        assert body["graph_stores"] == [
            {
                "backend": "neo4j",
                "connection": "analytics",
                "namespace": "contracts",
                "extraction": {"provider": "watsonx", "model_id": "granite", "sources": ["structure"]},
                "resolution": {
                    "strategy": "contextual",
                    "merge_above": 0.9,
                    "embedding": {"provider": "watsonx", "model_id": "slate"},
                },
                "retrievable": True,
            }
        ]

    def test_set_with_only_vector_stores_has_empty_graph_stores(self, client, repository):
        document_set_id = _create_set(repository=repository, card=_VECTOR_CARD)

        body = client.get(_url(document_set_id)).json()

        assert body["graph_stores"] == []
        assert [store["path"] for store in body["vector_stores"]] == ["docs"]
        assert body["acl_state"] == "unprotected"

    def test_set_without_a_card_returns_empty_lists_and_unknown_acl(self, client, repository):
        document_set_id = _create_set(repository=repository)

        body = client.get(_url(document_set_id)).json()

        assert (body["vector_stores"], body["graph_stores"], body["conflicts"]) == ([], [], [])
        assert (body["acl_state"], body["acl_protected"]) == ("unknown", True)

    def test_viewer_is_allowed(self, client, repository, current_user, auth_enabled):
        document_set_id = _create_set(repository=repository, card=_GRAPH_CARD)
        current_user["user"] = User(username="alice", roles=[Role.VIEWER])

        assert client.get(_url(document_set_id)).status_code == 200

    def test_unknown_document_set_returns_404(self, client):
        assert client.get(_url(_UNKNOWN_ID)).status_code == 404

    def test_malformed_uuid_returns_400(self, client):
        assert client.get(_url("not-a-uuid")).status_code == 400

    def test_response_holds_no_connection_detail(self, client, repository):
        document_set_id = _create_set(repository=repository, card=_GRAPH_CARD)

        text = json.dumps(client.get(_url(document_set_id)).json())

        assert "contracts" in text
        for canary in _CANARIES:
            assert canary not in text


def test_no_library_level_derivatives_route_exists(client):
    assert client.get("/document-libraries/550e8400-e29b-41d4-a716-446655440000/derivatives").status_code == 404
