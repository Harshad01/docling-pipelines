# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Route tests for the project field of /document-libraries.

The service, library repository and project repository are the production classes on real storage. The
tests follow openspec/changes/add-document-library-pages/specs/backend/document-libraries-api.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from docpipe.api.dependencies import get_document_library_service
from docpipe.api.routes.document_libraries import document_libraries_router
from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.application.services.document_set_project_service import (
    DocumentSetProjectService,
)
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.assets.flows.domain.models.flow import Flow
from docpipe.core.projects.adapters.repositories.local.local_project_repository import LocalProjectRepository
from tests.unit.api.routes.project_route_app import build_app
from tests.unit.core.assets.document_sets.project_builders import (
    UNKNOWN,
    duckdb_repository,
    make_project,
    make_set,
    make_set_in_projects,
)

BASE = "/document-libraries"


@pytest.fixture
def project_repository(tmp_path: Path) -> LocalProjectRepository:
    return LocalProjectRepository(base_dir=tmp_path / "projects")


@pytest.fixture
def library_repository(tmp_path: Path) -> DuckDBAssetRepository:
    return duckdb_repository(tmp_path, asset_type=DocumentLibrary, name="libraries")


@pytest.fixture
def set_repository(tmp_path: Path) -> DuckDBAssetRepository:
    return duckdb_repository(tmp_path, asset_type=DocumentSet, name="sets")


@pytest.fixture
def flow_repository(tmp_path: Path) -> LocalAssetRepository:
    return LocalAssetRepository(asset_type=Flow, storage_path=str(tmp_path / "flows"))


@pytest.fixture
def client(
    library_repository: DuckDBAssetRepository,
    project_repository: LocalProjectRepository,
    set_repository: DuckDBAssetRepository,
    flow_repository: LocalAssetRepository,
) -> TestClient:
    service = DocumentLibraryService(
        repository=library_repository,
        project_repository=project_repository,
        document_set_projects=DocumentSetProjectService(
            document_set_repository=set_repository,
            flow_repository=flow_repository,
            project_repository=project_repository,
        ),
    )
    app = build_app(document_libraries_router)
    app.dependency_overrides[get_document_library_service] = lambda: service
    return TestClient(app, raise_server_exceptions=False)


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

    def test_a_rejected_patch_keeps_the_members(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> None:
        project_id = make_project(project_repository, name="Support")
        member = make_set(set_repository, flow_repository, name="Member", project_id=project_id)
        library_id = client.post(BASE, json={"name": "Support Library", "project_id": project_id}).json()["library_id"]
        client.put(f"{BASE}/{library_id}/document-sets", params={"document_sets_ids": member})

        response = client.patch(f"{BASE}/{library_id}", json={"project_id": UNKNOWN, "document_set_ids": []})

        assert response.status_code == 400
        assert client.get(f"{BASE}/{library_id}").json()["document_set_ids"] == [member]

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


class TestListFilters:
    @pytest.fixture
    def seeded(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> dict[str, str]:
        """Two projects, a legacy library, and sets shared between libraries."""
        support = make_project(project_repository, name="Support")
        billing = make_project(project_repository, name="Billing")
        shared = make_set(set_repository, flow_repository, name="Shared", project_id=support)
        other = make_set(set_repository, flow_repository, name="Other", project_id=support)
        ids = {"support": support, "billing": billing, "shared": shared, "other": other}
        for name, project_id, members in [
            ("Support One", support, [shared]),
            ("Support Two", support, [shared, other]),
            ("Support Three", support, [other]),
            ("Billing One", billing, []),
            ("Legacy One", None, [shared]),
        ]:
            body = {"name": name, **({"project_id": project_id} if project_id else {})}
            library_id = client.post(BASE, json=body).json()["library_id"]
            ids[name] = library_id
            if members:
                client.put(f"{BASE}/{library_id}/document-sets", params={"document_sets_ids": ",".join(members)})
        return ids

    @staticmethod
    def names(response) -> list[str]:
        assert response.status_code == 200, response.text
        return [library["name"] for library in response.json()]

    def test_no_filter_lists_every_library_including_legacy_ones(self, client: TestClient, seeded: dict) -> None:
        assert sorted(self.names(client.get(BASE))) == [
            "Billing One",
            "Legacy One",
            "Support One",
            "Support Three",
            "Support Two",
        ]

    def test_the_project_filter_keeps_only_that_projects_libraries(self, client: TestClient, seeded: dict) -> None:
        listed = self.names(client.get(BASE, params={"project_id": seeded["support"]}))

        assert sorted(listed) == ["Support One", "Support Three", "Support Two"]

    def test_the_member_set_filter_keeps_libraries_containing_the_set(self, client: TestClient, seeded: dict) -> None:
        listed = self.names(client.get(BASE, params={"document_set_id": seeded["shared"]}))

        assert sorted(listed) == ["Legacy One", "Support One", "Support Two"]

    def test_both_filters_combine_with_and(self, client: TestClient, seeded: dict) -> None:
        params = {"project_id": seeded["support"], "document_set_id": seeded["shared"]}

        assert sorted(self.names(client.get(BASE, params=params))) == ["Support One", "Support Two"]

    def test_filters_apply_before_pagination(self, client: TestClient, seeded: dict) -> None:
        params = {"project_id": seeded["support"]}
        everything = self.names(client.get(BASE, params=params))

        assert len(everything) == 3
        assert self.names(client.get(BASE, params={**params, "limit": 2, "offset": 2})) == everything[2:]
        assert self.names(client.get(BASE, params={**params, "limit": 1, "offset": 1})) == everything[1:2]
        assert self.names(client.get(BASE, params={**params, "offset": 3})) == []

    def test_both_filters_and_pagination_combine(self, client: TestClient, seeded: dict) -> None:
        params = {"project_id": seeded["support"], "document_set_id": seeded["shared"]}
        everything = self.names(client.get(BASE, params=params))

        assert len(everything) == 2
        assert self.names(client.get(BASE, params={**params, "limit": 1, "offset": 1})) == everything[1:]
        assert self.names(client.get(BASE, params={**params, "limit": 1})) == everything[:1]
        assert self.names(client.get(BASE, params={**params, "offset": 2})) == []

    def test_no_match_returns_an_empty_array(self, client: TestClient, seeded: dict) -> None:
        params = {"project_id": seeded["billing"], "document_set_id": seeded["shared"]}
        response = client.get(BASE, params=params)

        assert response.status_code == 200
        assert response.json() == []

    @pytest.mark.parametrize("name", ["project_id", "document_set_id"])
    def test_a_malformed_filter_returns_400(self, client: TestClient, name: str) -> None:
        assert client.get(BASE, params={name: "not-a-uuid"}).status_code == 400

    def test_an_unknown_project_returns_404_instead_of_all_libraries(self, client: TestClient, seeded: dict) -> None:
        assert client.get(BASE, params={"project_id": UNKNOWN}).status_code == 404

    def test_an_unknown_set_returns_404_instead_of_all_libraries(self, client: TestClient, seeded: dict) -> None:
        assert client.get(BASE, params={"document_set_id": UNKNOWN}).status_code == 404

    def test_out_of_range_pagination_still_returns_400_with_a_filter(self, client: TestClient, seeded: dict) -> None:
        assert client.get(BASE, params={"project_id": seeded["support"], "limit": 0}).status_code == 400


class TestBulkAdd:
    @pytest.fixture
    def world(
        self,
        client: TestClient,
        project_repository: LocalProjectRepository,
        set_repository: DuckDBAssetRepository,
        flow_repository: LocalAssetRepository,
    ) -> dict[str, str]:
        """A project library and a legacy library, with sets produced in two projects and one unassigned."""
        support = make_project(project_repository, name="Support")
        billing = make_project(project_repository, name="Billing")
        sales = make_project(project_repository, name="Sales")
        return {
            "support": support,
            "shared": make_set_in_projects(
                set_repository, flow_repository, name="Shared", project_ids=[support, billing]
            ),
            "billing_library": client.post(BASE, json={"name": "Billing Library", "project_id": billing}).json()[
                "library_id"
            ],
            "sales_library": client.post(BASE, json={"name": "Sales Library", "project_id": sales}).json()[
                "library_id"
            ],
            "mine_1": make_set(set_repository, flow_repository, name="Mine 1", project_id=support),
            "mine_2": make_set(set_repository, flow_repository, name="Mine 2", project_id=support),
            "theirs": make_set(set_repository, flow_repository, name="Theirs", project_id=billing),
            "orphan": make_set(set_repository, flow_repository, name="Orphan"),
            "library": client.post(BASE, json={"name": "Support Library", "project_id": support}).json()["library_id"],
            "legacy": client.post(BASE, json={"name": "Legacy Library"}).json()["library_id"],
        }

    @staticmethod
    def add(client: TestClient, library_id: str, *set_ids: str):
        return client.put(f"{BASE}/{library_id}/document-sets", params={"document_sets_ids": ",".join(set_ids)})

    @staticmethod
    def members(client: TestClient, library_id: str) -> list[str]:
        return client.get(f"{BASE}/{library_id}").json()["document_set_ids"]

    def test_sets_produced_in_the_library_project_are_added(self, client: TestClient, world: dict) -> None:
        response = self.add(client, world["library"], world["mine_1"], world["mine_2"])

        assert response.status_code == 204
        assert sorted(self.members(client, world["library"])) == sorted([world["mine_1"], world["mine_2"]])

    def test_a_set_shared_by_two_projects_is_accepted_by_each_and_rejected_by_a_third(
        self, client: TestClient, world: dict
    ) -> None:
        assert self.add(client, world["library"], world["shared"]).status_code == 204
        assert self.add(client, world["billing_library"], world["shared"]).status_code == 204

        rejected = self.add(client, world["sales_library"], world["shared"])

        assert rejected.status_code == 400
        assert self.members(client, world["sales_library"]) == []

    def test_a_set_already_in_the_library_returns_400_and_adds_nothing_else(
        self, client: TestClient, world: dict
    ) -> None:
        self.add(client, world["library"], world["mine_1"])

        response = self.add(client, world["library"], world["mine_2"], world["mine_1"])

        assert response.status_code == 400
        assert self.members(client, world["library"]) == [world["mine_1"]]

    def test_a_mixed_request_returns_400_and_adds_nothing(self, client: TestClient, world: dict) -> None:
        response = self.add(client, world["library"], world["mine_1"], world["theirs"], world["orphan"])

        assert response.status_code == 400
        assert world["theirs"] in response.text
        assert world["orphan"] in response.text
        assert self.members(client, world["library"]) == []

    def test_a_rejected_request_keeps_the_existing_members(self, client: TestClient, world: dict) -> None:
        self.add(client, world["library"], world["mine_1"])

        response = self.add(client, world["library"], world["mine_2"], world["theirs"])

        assert response.status_code == 400
        assert self.members(client, world["library"]) == [world["mine_1"]]

    def test_an_unknown_set_returns_404_and_adds_nothing(self, client: TestClient, world: dict) -> None:
        response = self.add(client, world["library"], world["mine_1"], UNKNOWN)

        assert response.status_code == 404
        assert self.members(client, world["library"]) == []

    def test_a_legacy_library_still_accepts_any_set(self, client: TestClient, world: dict) -> None:
        response = self.add(client, world["legacy"], world["mine_1"], world["theirs"], world["orphan"])

        assert response.status_code == 204
        assert len(self.members(client, world["legacy"])) == 3

    def test_a_member_can_still_be_removed_after_its_producer_moves_project(
        self, client: TestClient, world: dict, flow_repository: LocalAssetRepository
    ) -> None:
        self.add(client, world["library"], world["mine_1"], world["mine_2"])
        for flow in flow_repository.find_all():
            flow.container_id = None
            flow_repository.update(asset=flow)

        response = client.delete(
            f"{BASE}/{world['library']}/document-sets", params={"document_sets_ids": world["mine_1"]}
        )

        assert response.status_code == 204
        assert self.members(client, world["library"]) == [world["mine_2"]]

    def test_a_member_can_still_be_removed_after_its_producer_is_deleted(
        self, client: TestClient, world: dict, flow_repository: LocalAssetRepository
    ) -> None:
        self.add(client, world["library"], world["mine_1"])
        for flow in flow_repository.find_all():
            flow_repository.delete(asset_id=flow.asset_id)

        response = client.delete(
            f"{BASE}/{world['library']}/document-sets", params={"document_sets_ids": world["mine_1"]}
        )

        assert response.status_code == 204
        assert self.members(client, world["library"]) == []

    def test_a_set_that_lost_its_project_is_rejected_for_new_adds(
        self, client: TestClient, world: dict, flow_repository: LocalAssetRepository
    ) -> None:
        for flow in flow_repository.find_all():
            flow_repository.delete(asset_id=flow.asset_id)

        assert self.add(client, world["library"], world["mine_1"]).status_code == 400
