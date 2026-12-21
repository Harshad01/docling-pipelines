# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Deleting a project must not delete, reassign or hide document libraries and document sets.

The project service, library service, set project service and every repository are the production classes on
real storage. The deletion removes the project and its flows, as before; the tests show that nothing
else changes.
"""

from pathlib import Path
from unittest.mock import Mock

import pytest

from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.application.services.document_set_project_service import (
    DocumentSetProjectService,
)
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardJob,
    DataCardRun,
)
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.assets.flows.application.services.flow_service import FlowService
from docpipe.core.assets.flows.domain.models.flow import Flow
from docpipe.core.job_management.domain.ports.job_stats_service import JobStatsService
from docpipe.core.models.actor_context import SYSTEM_ACTOR
from docpipe.core.projects.adapters.repositories.local.local_project_repository import LocalProjectRepository
from docpipe.core.projects.application.services.project_service import ProjectService
from docpipe.core.projects.domain.models.project import Project
from docpipe.exceptions.docpipe_exceptions import ProjectNotFoundException
from docpipe.storage.duck_db import DuckDBKeyValueStorage


def duckdb_repository(tmp_path: Path, *, asset_type: type, name: str) -> DuckDBAssetRepository:
    database_path = str(tmp_path / f"{name}.duckdb")
    return DuckDBAssetRepository(
        asset_type=asset_type,
        key_value_storage=DuckDBKeyValueStorage(database_path=database_path),
        database_path=database_path,
    )


class World:
    """A doomed project and a surviving one, each with a library and a produced set, plus a legacy library."""

    def __init__(self, tmp_path: Path) -> None:
        self.projects = LocalProjectRepository(base_dir=tmp_path / "projects")
        self.flows = LocalAssetRepository(asset_type=Flow, storage_path=str(tmp_path / "flows"))
        self.sets = duckdb_repository(tmp_path, asset_type=DocumentSet, name="sets")
        self.libraries = duckdb_repository(tmp_path, asset_type=DocumentLibrary, name="libraries")
        self.set_projects = DocumentSetProjectService(
            document_set_repository=self.sets, flow_repository=self.flows, project_repository=self.projects
        )
        self.library_service = DocumentLibraryService(
            repository=self.libraries, project_repository=self.projects, document_set_projects=self.set_projects
        )
        self.project_service = ProjectService(
            repository=self.projects,
            flow_repository=self.flows,
            flow_service=FlowService(repository=self.flows),
            job_stats_service=Mock(spec=JobStatsService),
        )
        self.doomed = self.projects.save(project=Project(name="Doomed")).project_id
        self.survivor = self.projects.save(project=Project(name="Survivor")).project_id
        self.doomed_set = self.produced_set(name="Doomed set", project_id=self.doomed)
        self.survivor_set = self.produced_set(name="Survivor set", project_id=self.survivor)
        self.doomed_library = self.library(name="Doomed library", project_id=self.doomed, members=[self.doomed_set])
        self.survivor_library = self.library(
            name="Survivor library", project_id=self.survivor, members=[self.survivor_set]
        )
        self.legacy_library = self.library(name="Legacy library", project_id=None, members=[self.doomed_set])

    def produced_set(self, *, name: str, project_id: str) -> str:
        flow = self.flows.save(
            asset=Flow(name=f"{name} flow", definition={"doc_type": "pipeline"}, container_id=project_id)
        )
        details = DataCardFlowDetails(id=flow.asset_id, jobs=[DataCardJob(id="job", runs=[DataCardRun(id="run")])])
        card = DataCard(flows=[DataCardFlow(type="docpipe_flow", details=details)])
        return self.sets.save(asset=DocumentSet(name=name, data_card=card)).asset_id

    def library(self, *, name: str, project_id: str | None, members: list[str]) -> str:
        library = DocumentLibrary(name=name, project_id=project_id, document_set_ids=members)
        return self.libraries.save(asset=library).library_id

    def delete_doomed_project(self) -> None:
        self.project_service.delete_project(project_id=self.doomed, actor=SYSTEM_ACTOR)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


class TestProjectDeletion:
    def test_the_project_and_its_flows_are_deleted_as_before(self, world: World) -> None:
        world.delete_doomed_project()

        assert not world.projects.exists(project_id=world.doomed)
        assert [flow.container_id for flow in world.flows.find_all()] == [world.survivor]

    def test_no_library_is_deleted(self, world: World) -> None:
        world.delete_doomed_project()

        assert {library.library_id for library in world.libraries.find_all()} == {
            world.doomed_library,
            world.survivor_library,
            world.legacy_library,
        }

    def test_a_library_of_the_deleted_project_is_not_reassigned(self, world: World) -> None:
        world.delete_doomed_project()

        kept = world.library_service.get_library(library_id=world.doomed_library)

        assert kept.project_id == world.doomed
        assert kept.document_set_ids == [world.doomed_set]

    def test_legacy_and_surviving_libraries_are_untouched(self, world: World) -> None:
        world.delete_doomed_project()

        legacy = world.library_service.get_library(library_id=world.legacy_library)
        survivor = world.library_service.get_library(library_id=world.survivor_library)

        assert (legacy.project_id, legacy.document_set_ids) == (None, [world.doomed_set])
        assert (survivor.project_id, survivor.document_set_ids) == (world.survivor, [world.survivor_set])

    def test_no_document_set_is_deleted(self, world: World) -> None:
        world.delete_doomed_project()

        assert {document_set.asset_id for document_set in world.sets.find_all()} == {
            world.doomed_set,
            world.survivor_set,
        }

    def test_the_unfiltered_library_list_still_shows_every_library(self, world: World) -> None:
        world.delete_doomed_project()

        assert len(world.library_service.list_libraries()) == 3

    def test_the_deleted_project_can_no_longer_be_used_as_a_filter(self, world: World) -> None:
        world.delete_doomed_project()

        with pytest.raises(ProjectNotFoundException):
            world.library_service.list_libraries(project_id=world.doomed)

    def test_members_of_a_library_of_the_deleted_project_can_be_removed(self, world: World) -> None:
        world.delete_doomed_project()

        world.library_service.remove_document_sets_bulk(
            library_id=world.doomed_library, document_set_ids=[world.doomed_set]
        )

        assert world.library_service.get_library(library_id=world.doomed_library).document_set_ids == []

    def test_the_set_of_the_deleted_project_is_still_listed_by_the_containing_filter(self, world: World) -> None:
        world.delete_doomed_project()

        listed = world.library_service.list_libraries(document_set_id=world.doomed_set)

        assert {library.library_id for library in listed} == {world.doomed_library, world.legacy_library}
