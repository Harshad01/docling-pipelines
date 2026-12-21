"""Route tests for the project field of /document-libraries.

The service, library repository and project repository are the production classes on real storage. The
tests follow openspec/changes/add-document-library-pages/specs/backend/document-libraries-api.
"""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api.dependencies import get_document_library_service
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.routes.document_libraries import document_libraries_router
from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.projects.adapters.repositories.local.local_project_repository import LocalProjectRepository
from docpipe.core.projects.domain.models.project import Project
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.storage.duck_db import DuckDBKeyValueStorage

BASE = "/document-libraries"
UNKNOWN = "99999999-9999-4999-8999-999999999999"


@pytest.fixture
def project_repository(tmp_path: Path) -> LocalProjectRepository:
    return LocalProjectRepository(base_dir=tmp_path / "projects")


@pytest.fixture
def library_repository(tmp_path: Path) -> DuckDBAssetRepository:
    database_path = str(tmp_path / "libraries.duckdb")
    return DuckDBAssetRepository(
        asset_type=DocumentLibrary,
        key_value_storage=DuckDBKeyValueStorage(database_path=database_path),
        database_path=database_path,
    )


@pytest.fixture
def client(library_repository: DuckDBAssetRepository, project_repository: LocalProjectRepository) -> TestClient:
    service = DocumentLibraryService(repository=library_repository, project_repository=project_repository)
    app = FastAPI()
    app.include_router(document_libraries_router)
    app.add_exception_handler(DocpipeException, docpipe_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, generic_exception_handler)
    app.dependency_overrides[get_document_library_service] = lambda: service
    return TestClient(app, raise_server_exceptions=False)


def make_project(repository: LocalProjectRepository, *, name: str) -> str:
    return repository.save(project=Project(name=name)).project_id


class TestCreate:
    def test_a_library_is_created_in_an_existing_project(
        self, client: TestClient, project_repository: LocalProjectRepository
    ) -> None:
        project_id = make_project(project_repository, name="Support")

        created = client.post(BASE, json={"name": "Support Library", "project_id": project_id})

        assert created.status_code == 201
        assert created.json()["project_id"] == project_id
        assert client.get(f"{BASE}/{created.json()['library_id']}").json()["project_id"] == project_id

    def test_a_request_without_a_project_creates_an_unassigned_library(self, client: TestClient) -> None:
        created = client.post(BASE, json={"name": "Plain Library"})

        assert created.status_code == 201
        assert created.json()["project_id"] is None

    def test_an_unknown_project_returns_404_and_creates_nothing(self, client: TestClient) -> None:
        response = client.post(BASE, json={"name": "Support Library", "project_id": UNKNOWN})

        assert response.status_code == 404
        assert client.get(BASE).json() == []

    @pytest.mark.parametrize("project_id", ["not-a-uuid", "", 7])
    def test_a_malformed_project_returns_400(self, client: TestClient, project_id: object) -> None:
        response = client.post(BASE, json={"name": "Support Library", "project_id": project_id})

        assert response.status_code == 400

    def test_the_name_stays_unique_across_projects(
        self, client: TestClient, project_repository: LocalProjectRepository
    ) -> None:
        first = make_project(project_repository, name="Support")
        second = make_project(project_repository, name="Billing")
        client.post(BASE, json={"name": "Shared Name", "project_id": first})

        assert client.post(BASE, json={"name": "Shared Name", "project_id": second}).status_code == 409


class TestPatch:
    def test_a_project_in_the_body_is_rejected_and_the_assignment_is_kept(
        self, client: TestClient, project_repository: LocalProjectRepository
    ) -> None:
        project_id = make_project(project_repository, name="Support")
        other_id = make_project(project_repository, name="Billing")
        library_id = client.post(BASE, json={"name": "Support Library", "project_id": project_id}).json()["library_id"]

        response = client.patch(f"{BASE}/{library_id}", json={"project_id": other_id, "description": "moved"})

        assert response.status_code == 400
        reloaded = client.get(f"{BASE}/{library_id}").json()
        assert (reloaded["project_id"], reloaded["description"]) == (project_id, None)

    @pytest.mark.parametrize("value", [None, "not-a-uuid"])
    def test_any_project_value_is_rejected(self, client: TestClient, value: object) -> None:
        library_id = client.post(BASE, json={"name": "Plain Library"}).json()["library_id"]

        assert client.patch(f"{BASE}/{library_id}", json={"project_id": value}).status_code == 400

    def test_other_fields_still_update_and_keep_the_project(
        self, client: TestClient, project_repository: LocalProjectRepository
    ) -> None:
        project_id = make_project(project_repository, name="Support")
        library_id = client.post(BASE, json={"name": "Support Library", "project_id": project_id}).json()["library_id"]

        response = client.patch(f"{BASE}/{library_id}", json={"description": "updated"})

        assert response.status_code == 200
        assert (response.json()["description"], response.json()["project_id"]) == ("updated", project_id)
