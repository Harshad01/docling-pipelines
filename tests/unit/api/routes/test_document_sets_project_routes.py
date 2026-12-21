# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Route tests for the project filter of GET /document-sets.

The set service, project service and every repository are the production classes on real storage. The
tests follow openspec/changes/add-document-library-pages/specs/backend/document-sets-api.
"""

from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from docpipe.api.dependencies import (
    get_document_library_service,
    get_document_set_project_service,
    get_document_set_service,
)
from docpipe.api.dto.document_library_dto import DocumentLibrary as DocumentLibraryResponse
from docpipe.api.middleware.error_handler import (
    docpipe_exception_handler,
    generic_exception_handler,
    http_exception_handler,
    validation_exception_handler,
)
from docpipe.api.routes.document_sets import document_sets_router
from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.application.services.document_set_project_service import (
    DocumentSetProjectService,
)
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardJob,
    DataCardRun,
)
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.assets.flows.domain.models.flow import Flow
from docpipe.core.projects.adapters.repositories.local.local_project_repository import LocalProjectRepository
from docpipe.core.projects.domain.models.project import Project
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.storage.duck_db import DuckDBKeyValueStorage

BASE = "/document-sets"
UNKNOWN = "99999999-9999-4999-8999-999999999999"


@pytest.fixture
def project_repository(tmp_path: Path) -> LocalProjectRepository:
    return LocalProjectRepository(base_dir=tmp_path / "projects")


@pytest.fixture
def set_repository(tmp_path: Path) -> DuckDBAssetRepository:
    database_path = str(tmp_path / "sets.duckdb")
    return DuckDBAssetRepository(
        asset_type=DocumentSet,
        key_value_storage=DuckDBKeyValueStorage(database_path=database_path),
        database_path=database_path,
    )


@pytest.fixture
def library_repository(tmp_path: Path) -> DuckDBAssetRepository:
    database_path = str(tmp_path / "libraries.duckdb")
    return DuckDBAssetRepository(
        asset_type=DocumentLibrary,
        key_value_storage=DuckDBKeyValueStorage(database_path=database_path),
        database_path=database_path,
    )


@pytest.fixture
def flow_repository(tmp_path: Path) -> LocalAssetRepository:
    return LocalAssetRepository(asset_type=Flow, storage_path=str(tmp_path / "flows"))


@pytest.fixture
def client(
    project_repository: LocalProjectRepository,
    set_repository: DuckDBAssetRepository,
    library_repository: DuckDBAssetRepository,
    flow_repository: LocalAssetRepository,
) -> TestClient:
    attachments = Mock()
    attachments.get.return_value = None
    set_service = DocumentSetService(
        metadata_repository=set_repository, data_store=Mock(), attachment_repository=attachments
    )
    project_service = DocumentSetProjectService(
        document_set_repository=set_repository,
        flow_repository=flow_repository,
        project_repository=project_repository,
    )
    library_service = DocumentLibraryService(
        repository=library_repository,
        project_repository=project_repository,
        document_set_projects=project_service,
    )
    app = FastAPI()
    app.include_router(document_sets_router)
    app.add_exception_handler(DocpipeException, docpipe_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, generic_exception_handler)
    app.dependency_overrides[get_document_set_service] = lambda: set_service
    app.dependency_overrides[get_document_set_project_service] = lambda: project_service
    app.dependency_overrides[get_document_library_service] = lambda: library_service
    return TestClient(app, raise_server_exceptions=False)


def make_project(repository: LocalProjectRepository, *, name: str) -> str:
    return repository.save(project=Project(name=name)).project_id


def make_set(
    repository: DuckDBAssetRepository, flows: LocalAssetRepository, *, name: str, project_id: str | None = None
) -> str:
    """Save a set; with a project, its card records a run of a flow that lives in that project."""
    card = None
    if project_id is not None:
        flow = flows.save(asset=Flow(name=f"{name} flow", definition={"doc_type": "pipeline"}, container_id=project_id))
        details = DataCardFlowDetails(id=flow.asset_id, jobs=[DataCardJob(id="job", runs=[DataCardRun(id="run")])])
        card = DataCard(flows=[DataCardFlow(type="docpipe_flow", details=details)])
    return repository.save(asset=DocumentSet(name=name, data_card=card)).asset_id


def listed_ids(response) -> list[str]:
    return [item["id"] for item in response.json()["items"]]


class TestProjectFilter:
    def test_only_the_sets_produced_in_the_project_are_listed(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> None:
        support = make_project(project_repository, name="Support")
        sales = make_project(project_repository, name="Sales")
        mine = make_set(set_repository, flow_repository, name="Mine", project_id=support)
        make_set(set_repository, flow_repository, name="Theirs", project_id=sales)
        make_set(set_repository, flow_repository, name="Orphan")

        response = client.get(BASE, params={"project_id": support})

        assert response.status_code == 200
        assert listed_ids(response) == [mine]

    def test_the_offset_counts_matching_sets_only(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> None:
        support = make_project(project_repository, name="Support")
        sales = make_project(project_repository, name="Sales")
        for index in range(3):
            make_set(set_repository, flow_repository, name=f"Support {index}", project_id=support)
            make_set(set_repository, flow_repository, name=f"Sales {index}", project_id=sales)
        everything = listed_ids(client.get(BASE, params={"project_id": support}))

        page = client.get(BASE, params={"project_id": support, "limit": 2, "offset": 1})

        assert len(everything) == 3
        assert listed_ids(page) == everything[1:3]

    def test_total_is_the_size_of_the_page(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> None:
        support = make_project(project_repository, name="Support")
        for index in range(3):
            make_set(set_repository, flow_repository, name=f"Support {index}", project_id=support)

        body = client.get(BASE, params={"project_id": support, "limit": 2}).json()

        assert body["total"] == 2
        assert body["limit"] == 2
        assert body["offset"] == 0

    def test_a_project_without_sets_returns_an_empty_page(
        self, client: TestClient, project_repository: LocalProjectRepository
    ) -> None:
        empty = make_project(project_repository, name="Empty")

        response = client.get(BASE, params={"project_id": empty})

        assert response.status_code == 200
        assert response.json()["items"] == []
        assert response.json()["total"] == 0

    def test_an_unknown_project_returns_404_and_not_the_global_list(
        self,
        client: TestClient,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> None:
        make_set(set_repository, flow_repository, name="Any")

        response = client.get(BASE, params={"project_id": UNKNOWN})

        assert response.status_code == 404
        assert "items" not in response.json()

    @pytest.mark.parametrize("value", ["not-a-uuid", "123", "x" * 36])
    def test_a_malformed_project_returns_400(self, client: TestClient, value: str) -> None:
        response = client.get(BASE, params={"project_id": value})

        assert response.status_code == 400

    def test_a_set_moves_with_its_producer_flow(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> None:
        support = make_project(project_repository, name="Support")
        sales = make_project(project_repository, name="Sales")
        set_id = make_set(set_repository, flow_repository, name="Moving", project_id=support)
        producer = flow_repository.find_all()[0]
        producer.container_id = sales
        flow_repository.update(asset=producer)

        assert listed_ids(client.get(BASE, params={"project_id": support})) == []
        assert listed_ids(client.get(BASE, params={"project_id": sales})) == [set_id]


class TestNoFilter:
    def test_the_list_without_a_project_is_unchanged(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> None:
        support = make_project(project_repository, name="Support")
        mine = make_set(set_repository, flow_repository, name="Mine", project_id=support)
        orphan = make_set(set_repository, flow_repository, name="Orphan")

        response = client.get(BASE)

        assert response.status_code == 200
        assert set(listed_ids(response)) == {mine, orphan}
        assert response.json()["total"] == 2


class TestContainingLibraries:
    @pytest.fixture
    def world(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
        library_repository: DuckDBAssetRepository,
    ) -> dict[str, str]:
        """One set held by libraries of two projects and a legacy library, and one set held by none."""
        support = make_project(project_repository, name="Support")
        billing = make_project(project_repository, name="Billing")
        shared = make_set(set_repository, flow_repository, name="Shared", project_id=support)
        world = {
            "support": support,
            "billing": billing,
            "shared": shared,
            "lonely": make_set(set_repository, flow_repository, name="Lonely", project_id=support),
        }
        for name, project_id in [
            ("Support A", support),
            ("Support B", support),
            ("Billing A", billing),
            ("Legacy", None),
        ]:
            library = DocumentLibrary(name=name, project_id=project_id, document_set_ids=[shared])
            world[name] = library_repository.save(asset=library).library_id
        return world

    @staticmethod
    def names(response) -> list[str]:
        assert response.status_code == 200, response.text
        return [library["name"] for library in response.json()]

    def test_every_library_that_contains_the_set_is_returned(self, client: TestClient, world: dict) -> None:
        response = client.get(f"{BASE}/{world['shared']}/document-libraries")

        assert sorted(self.names(response)) == ["Billing A", "Legacy", "Support A", "Support B"]

    def test_the_response_is_the_library_dto_array(self, client: TestClient, world: dict) -> None:
        response = client.get(f"{BASE}/{world['shared']}/document-libraries", params={"project_id": world["billing"]})

        assert response.status_code == 200
        assert len(response.json()) == 1
        library = response.json()[0]
        assert set(library) <= set(DocumentLibraryResponse.model_fields)
        assert (library["library_id"], library["project_id"]) == (world["Billing A"], world["billing"])
        assert library["document_set_ids"] == [world["shared"]]

    def test_the_project_filter_keeps_only_that_projects_libraries(self, client: TestClient, world: dict) -> None:
        response = client.get(f"{BASE}/{world['shared']}/document-libraries", params={"project_id": world["support"]})

        assert sorted(self.names(response)) == ["Support A", "Support B"]

    def test_a_set_in_no_library_returns_an_empty_array(self, client: TestClient, world: dict) -> None:
        response = client.get(f"{BASE}/{world['lonely']}/document-libraries")

        assert response.status_code == 200
        assert response.json() == []

    def test_the_project_filter_applies_before_pagination(self, client: TestClient, world: dict) -> None:
        url = f"{BASE}/{world['shared']}/document-libraries"
        everything = self.names(client.get(url, params={"project_id": world["support"]}))

        page = client.get(url, params={"project_id": world["support"], "limit": 1, "offset": 1})

        assert len(everything) == 2
        assert self.names(page) == everything[1:]

    @pytest.mark.parametrize(("name", "value"), [("limit", 0), ("limit", 101), ("limit", 1001), ("offset", -1)])
    def test_out_of_range_pagination_returns_400(self, client: TestClient, world: dict, name: str, value: int) -> None:
        response = client.get(f"{BASE}/{world['shared']}/document-libraries", params={name: value})

        assert response.status_code == 400

    def test_a_malformed_set_returns_400(self, client: TestClient) -> None:
        assert client.get(f"{BASE}/not-a-uuid/document-libraries").status_code == 400

    def test_a_malformed_project_returns_400(self, client: TestClient, world: dict) -> None:
        response = client.get(f"{BASE}/{world['shared']}/document-libraries", params={"project_id": "nope"})

        assert response.status_code == 400

    def test_an_unknown_set_returns_404(self, client: TestClient, world: dict) -> None:
        assert client.get(f"{BASE}/{UNKNOWN}/document-libraries").status_code == 404

    def test_an_unknown_project_returns_404_instead_of_all_libraries(self, client: TestClient, world: dict) -> None:
        response = client.get(f"{BASE}/{world['shared']}/document-libraries", params={"project_id": UNKNOWN})

        assert response.status_code == 404

    def test_the_set_and_the_memberships_are_unchanged(
        self, client: TestClient, world: dict, library_repository: DuckDBAssetRepository
    ) -> None:
        before = client.get(f"{BASE}/{world['shared']}").json()

        client.get(f"{BASE}/{world['shared']}/document-libraries")

        assert client.get(f"{BASE}/{world['shared']}").json() == before
        assert all(library.document_set_ids == [world["shared"]] for library in library_repository.find_all())
