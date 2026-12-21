"""Producing-project association of document sets, on real asset and project repositories.

A set belongs to the projects of the live flows its data card records with at least one run. Nothing is
stored on the set, so the tests move flows between projects and delete them to check the live reading.
"""

from pathlib import Path

import pytest

from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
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
from docpipe.core.assets.flows.domain.models.flow import Flow
from docpipe.core.projects.adapters.repositories.local.local_project_repository import LocalProjectRepository
from docpipe.core.projects.domain.models.project import Project
from docpipe.exceptions.docpipe_exceptions import DocpipeException, ProjectNotFoundException
from docpipe.storage.duck_db import DuckDBKeyValueStorage

UNKNOWN = "99999999-9999-4999-8999-999999999999"


class World:
    """Real repositories plus small builders for projects, flows and sets."""

    def __init__(self, *, root: Path) -> None:
        database_path = str(root / "sets.duckdb")
        self.sets = DuckDBAssetRepository(
            asset_type=DocumentSet,
            key_value_storage=DuckDBKeyValueStorage(database_path=database_path),
            database_path=database_path,
        )
        self.flows = LocalAssetRepository(asset_type=Flow, storage_path=str(root / "flows"))
        self.projects = LocalProjectRepository(base_dir=root / "projects")
        self.service = DocumentSetProjectService(
            document_set_repository=self.sets, flow_repository=self.flows, project_repository=self.projects
        )

    def project(self, *, name: str) -> str:
        return self.projects.save(project=Project(name=name)).project_id

    def flow(self, *, name: str, project_id: str | None) -> Flow:
        return self.flows.save(asset=Flow(name=name, definition={"doc_type": "pipeline"}, container_id=project_id))

    def document_set(self, *, name: str, producers: list[str] | None = None, with_run: bool = True) -> DocumentSet:
        """Save a set whose card records one flow entry per producer ID."""
        card = None
        if producers is not None:
            runs = [DataCardRun(id="run-1")] if with_run else []
            card = DataCard(
                flows=[
                    DataCardFlow(
                        type="docpipe_flow",
                        details=DataCardFlowDetails(id=producer, jobs=[DataCardJob(id="job-1", runs=runs)]),
                    )
                    for producer in producers
                ]
            )
        return self.sets.save(asset=DocumentSet(name=name, data_card=card))

    def ids(self, *, project_id: str, limit: int = 100, offset: int = 0) -> list[str]:
        listed = self.service.list_document_sets(project_id=project_id, limit=limit, offset=offset)
        return [document_set.asset_id for document_set in listed]


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(root=tmp_path)


class TestAssociation:
    def test_a_set_belongs_to_the_project_of_its_producing_flow(self, world: World) -> None:
        project = world.project(name="Support")
        flow = world.flow(name="ingest", project_id=project)
        document_set = world.document_set(name="Articles", producers=[flow.asset_id])

        assert world.service.producing_project_ids(document_set_id=document_set.asset_id) == {project}

    def test_producers_in_two_projects_associate_the_set_with_both_once_each(self, world: World) -> None:
        first, second = world.project(name="Support"), world.project(name="Billing")
        in_first = world.flow(name="ingest one", project_id=first)
        also_in_first = world.flow(name="ingest two", project_id=first)
        in_second = world.flow(name="ingest three", project_id=second)
        document_set = world.document_set(
            name="Shared", producers=[in_first.asset_id, also_in_first.asset_id, in_second.asset_id]
        )

        assert world.service.producing_project_ids(document_set_id=document_set.asset_id) == {first, second}
        assert world.ids(project_id=first) == [document_set.asset_id]
        assert world.ids(project_id=second) == [document_set.asset_id]

    @pytest.mark.parametrize("producer", ["inline-flow-name", "../escape", "", UNKNOWN])
    def test_inline_and_missing_producers_invent_no_project(self, world: World, producer: str) -> None:
        project = world.project(name="Support")
        world.flow(name="ingest", project_id=project)
        document_set = world.document_set(name="Articles", producers=[producer])

        assert world.service.producing_project_ids(document_set_id=document_set.asset_id) == set()
        assert world.ids(project_id=project) == []

    def test_a_deleted_producer_removes_the_association(self, world: World) -> None:
        project = world.project(name="Support")
        flow = world.flow(name="ingest", project_id=project)
        document_set = world.document_set(name="Articles", producers=[flow.asset_id])

        world.flows.delete(asset_id=flow.asset_id)

        assert world.ids(project_id=project) == []
        assert world.sets.find_by_id(asset_id=document_set.asset_id) is not None

    def test_a_flow_without_a_recorded_run_gives_no_association(self, world: World) -> None:
        project = world.project(name="Support")
        flow = world.flow(name="ingest", project_id=project)
        world.document_set(name="Articles", producers=[flow.asset_id], with_run=False)

        assert world.ids(project_id=project) == []

    def test_a_set_without_a_data_card_has_no_project(self, world: World) -> None:
        project = world.project(name="Support")
        document_set = world.document_set(name="Articles")

        assert world.service.producing_project_ids(document_set_id=document_set.asset_id) == set()
        assert world.ids(project_id=project) == []

    def test_a_producer_without_a_project_gives_no_association(self, world: World) -> None:
        project = world.project(name="Support")
        flow = world.flow(name="ingest", project_id=None)
        world.document_set(name="Articles", producers=[flow.asset_id])

        assert world.ids(project_id=project) == []

    def test_moving_the_producer_moves_the_association_without_rewriting_the_card(self, world: World) -> None:
        first, second = world.project(name="Support"), world.project(name="Billing")
        flow = world.flow(name="ingest", project_id=first)
        document_set = world.document_set(name="Articles", producers=[flow.asset_id])
        card_before = world.sets.find_by_id(asset_id=document_set.asset_id).data_card.to_dict()

        flow.container_id = second
        world.flows.update(asset=flow)

        assert world.ids(project_id=first) == []
        assert world.ids(project_id=second) == [document_set.asset_id]
        assert world.sets.find_by_id(asset_id=document_set.asset_id).data_card.to_dict() == card_before

    def test_an_unknown_set_is_not_found(self, world: World) -> None:
        with pytest.raises(DocpipeException) as error:
            world.service.producing_project_ids(document_set_id=UNKNOWN)

        assert error.value.status_code == 404


class TestListing:
    def test_filtering_happens_before_pagination(self, world: World) -> None:
        project = world.project(name="Support")
        other = world.project(name="Billing")
        mine = world.flow(name="mine", project_id=project)
        theirs = world.flow(name="theirs", project_id=other)
        for index in range(5):
            world.document_set(name=f"Mine {index}", producers=[mine.asset_id])
            world.document_set(name=f"Theirs {index}", producers=[theirs.asset_id])
        everything = world.ids(project_id=project)

        assert len(everything) == 5
        assert world.ids(project_id=project, limit=2, offset=2) == everything[2:4]
        assert world.ids(project_id=project, limit=2, offset=4) == everything[4:]
        assert world.ids(project_id=project, limit=2, offset=5) == []

    def test_a_project_without_sets_lists_nothing(self, world: World) -> None:
        assert world.ids(project_id=world.project(name="Support")) == []

    def test_an_unknown_project_is_not_found_and_never_falls_back_to_all_sets(self, world: World) -> None:
        world.document_set(name="Articles")

        with pytest.raises(ProjectNotFoundException):
            world.service.list_document_sets(project_id=UNKNOWN, limit=10, offset=0)


class TestEligibility:
    def test_sets_produced_in_the_project_are_eligible(self, world: World) -> None:
        project = world.project(name="Support")
        flow = world.flow(name="ingest", project_id=project)
        document_set = world.document_set(name="Articles", producers=[flow.asset_id])

        world.service.require_eligible(project_id=project, document_set_ids=[document_set.asset_id])

    def test_one_ineligible_set_rejects_the_whole_request_with_400(self, world: World) -> None:
        project, other = world.project(name="Support"), world.project(name="Billing")
        mine = world.flow(name="mine", project_id=project)
        theirs = world.flow(name="theirs", project_id=other)
        eligible = world.document_set(name="Mine", producers=[mine.asset_id])
        foreign = world.document_set(name="Theirs", producers=[theirs.asset_id])
        unassigned = world.document_set(name="Unassigned")

        for bad in (foreign, unassigned):
            with pytest.raises(DocpipeException) as error:
                world.service.require_eligible(project_id=project, document_set_ids=[eligible.asset_id, bad.asset_id])
            assert error.value.status_code == 400
            assert bad.asset_id in str(error.value)

    def test_an_unknown_set_is_not_found(self, world: World) -> None:
        project = world.project(name="Support")

        with pytest.raises(DocpipeException) as error:
            world.service.require_eligible(project_id=project, document_set_ids=[UNKNOWN])

        assert error.value.status_code == 404
