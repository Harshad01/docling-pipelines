# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Project assignment of document libraries through the service: create validates the project."""

from pathlib import Path

import pytest

from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.projects.adapters.repositories.local.local_project_repository import LocalProjectRepository
from docpipe.core.projects.domain.models.project import Project
from docpipe.exceptions.docpipe_exceptions import DocpipeException, ProjectNotFoundException
from tests.unit.core.assets.document_sets.project_builders import duckdb_repository

UNKNOWN_PROJECT = "99999999-9999-4999-8999-999999999999"


@pytest.fixture
def library_repository(tmp_path: Path) -> DuckDBAssetRepository:
    return duckdb_repository(tmp_path, asset_type=DocumentLibrary, name="libraries")


@pytest.fixture
def project_repository(tmp_path: Path) -> LocalProjectRepository:
    return LocalProjectRepository(base_dir=tmp_path / "projects")


@pytest.fixture
def project(project_repository: LocalProjectRepository) -> Project:
    return project_repository.save(project=Project(name="Support"))


@pytest.fixture
def service(
    library_repository: DuckDBAssetRepository, project_repository: LocalProjectRepository
) -> DocumentLibraryService:
    return DocumentLibraryService(repository=library_repository, project_repository=project_repository)


class TestCreateWithProject:
    def test_an_existing_project_is_stored_on_the_library(
        self, service: DocumentLibraryService, project: Project
    ) -> None:
        created = service.create_library(name="Support Library", project_id=project.project_id)

        assert service.get_library(library_id=created.library_id).project_id == project.project_id

    def test_an_unknown_project_is_not_found_and_nothing_is_stored(self, service: DocumentLibraryService) -> None:
        with pytest.raises(ProjectNotFoundException) as error:
            service.create_library(name="Support Library", project_id=UNKNOWN_PROJECT)

        assert error.value.status_code == 404
        assert service.list_libraries() == []

    def test_a_library_without_a_project_needs_no_project_lookup(
        self, library_repository: DuckDBAssetRepository
    ) -> None:
        service = DocumentLibraryService(repository=library_repository)

        created = service.create_library(name="Plain Library")

        assert created.project_id is None

    def test_a_project_without_a_configured_project_repository_is_a_server_error(
        self, library_repository: DuckDBAssetRepository
    ) -> None:
        service = DocumentLibraryService(repository=library_repository)

        with pytest.raises(DocpipeException) as error:
            service.create_library(name="Support Library", project_id=UNKNOWN_PROJECT)

        assert error.value.status_code == 500

    def test_the_global_name_is_still_unique_across_projects(
        self, service: DocumentLibraryService, project: Project, project_repository: LocalProjectRepository
    ) -> None:
        other = project_repository.save(project=Project(name="Billing"))
        service.create_library(name="Shared Name", project_id=project.project_id)

        with pytest.raises(DocpipeException) as error:
            service.create_library(name="Shared Name", project_id=other.project_id)

        assert error.value.status_code == 409


class TestListFilterConfiguration:
    def test_a_project_filter_without_a_project_repository_is_a_server_error(
        self, library_repository: DuckDBAssetRepository
    ) -> None:
        service = DocumentLibraryService(repository=library_repository)

        with pytest.raises(DocpipeException) as error:
            service.list_libraries(project_id=UNKNOWN_PROJECT)

        assert error.value.status_code == 500

    def test_a_set_filter_without_the_set_project_reader_is_a_server_error(
        self, library_repository: DuckDBAssetRepository
    ) -> None:
        service = DocumentLibraryService(repository=library_repository)

        with pytest.raises(DocpipeException) as error:
            service.list_libraries(document_set_id=UNKNOWN_PROJECT)

        assert error.value.status_code == 500

    def test_without_filters_the_list_needs_no_project_collaborators(
        self, library_repository: DuckDBAssetRepository
    ) -> None:
        service = DocumentLibraryService(repository=library_repository)
        service.create_library(name="Plain Library")

        assert [library.name for library in service.list_libraries(limit=10, offset=0)] == ["Plain Library"]


class TestFilteredListOnFileStorage:
    def test_the_pages_follow_the_order_of_the_unfiltered_list(
        self, tmp_path: Path, project: Project, project_repository: LocalProjectRepository
    ) -> None:
        repository = LocalAssetRepository(asset_type=DocumentLibrary, storage_path=str(tmp_path / "local-libraries"))
        service = DocumentLibraryService(repository=repository, project_repository=project_repository)
        for name in ["Delta", "Alpha", "Echo", "Bravo", "Foxtrot", "Charlie"]:
            service.create_library(name=name, project_id=project.project_id)
            service.create_library(name=f"Legacy {name}")
        in_project = [
            library.library_id for library in service.list_libraries() if library.project_id == project.project_id
        ]

        def page(*, limit: int | None = None, offset: int | None = None) -> list[str]:
            listed = service.list_libraries(project_id=project.project_id, limit=limit, offset=offset)
            return [library.library_id for library in listed]

        assert page() == in_project
        assert page(limit=2, offset=1) == in_project[1:3]
        assert page(limit=3, offset=4) == in_project[4:]


class TestBulkAddConfiguration:
    def test_a_project_library_without_the_set_project_reader_is_a_server_error(
        self, library_repository: DuckDBAssetRepository, project_repository: LocalProjectRepository, project: Project
    ) -> None:
        service = DocumentLibraryService(repository=library_repository, project_repository=project_repository)
        library = service.create_library(name="Support Library", project_id=project.project_id)

        with pytest.raises(DocpipeException) as error:
            service.add_document_sets_bulk(library_id=library.library_id, document_set_ids=[UNKNOWN_PROJECT])

        assert error.value.status_code == 500
        assert service.get_library(library_id=library.library_id).document_set_ids == []

    def test_a_legacy_library_needs_no_set_project_reader(self, library_repository: DuckDBAssetRepository) -> None:
        service = DocumentLibraryService(repository=library_repository)
        library = service.create_library(name="Plain Library")

        service.add_document_sets_bulk(library_id=library.library_id, document_set_ids=[UNKNOWN_PROJECT])

        assert service.get_library(library_id=library.library_id).document_set_ids == [UNKNOWN_PROJECT]
