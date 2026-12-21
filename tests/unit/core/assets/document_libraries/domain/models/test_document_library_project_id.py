# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Nullable project_id on the DocumentLibrary domain model and its storage round trip."""

from pathlib import Path

import pytest

from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.storage.duck_db import DuckDBKeyValueStorage

PROJECT_ID = "cccccccc-0000-0000-0000-000000000003"


@pytest.fixture(params=["duckdb", "local"])
def repository(request: pytest.FixtureRequest, tmp_path: Path):
    """The configured asset repository adapters, each backed by real storage."""
    if request.param == "duckdb":
        database_path = str(tmp_path / "libraries.duckdb")
        return DuckDBAssetRepository(
            asset_type=DocumentLibrary,
            key_value_storage=DuckDBKeyValueStorage(database_path=database_path),
            database_path=database_path,
        )
    return LocalAssetRepository(asset_type=DocumentLibrary, storage_path=str(tmp_path / "libraries"))


class TestDomain:
    def test_a_new_library_has_no_project(self) -> None:
        assert DocumentLibrary.create(name="Plain Library").project_id is None

    def test_create_keeps_the_project(self) -> None:
        library = DocumentLibrary.create(name="Assigned Library", project_id=PROJECT_ID)

        assert library.project_id == PROJECT_ID
        assert library.to_dict()["project_id"] == PROJECT_ID

    def test_a_record_without_project_id_loads_as_unassigned(self) -> None:
        record = {"library_id": "lib-1", "name": "Legacy Library", "document_set_ids": ["set-1"]}

        library = DocumentLibrary.from_dict(data=record)

        assert library.project_id is None
        assert library.document_set_ids == ["set-1"]

    def test_a_non_string_project_is_invalid(self) -> None:
        library = DocumentLibrary.create(name="Assigned Library")
        library.project_id = 7  # type: ignore[assignment]

        with pytest.raises(DocpipeException) as error:
            library.validate()

        assert error.value.status_code == 400


class TestRepositoryRoundTrip:
    def test_an_assigned_library_keeps_its_project(self, repository) -> None:
        saved = repository.save(asset=DocumentLibrary.create(name="Assigned Library", project_id=PROJECT_ID))

        assert repository.find_by_id(asset_id=saved.asset_id).project_id == PROJECT_ID
        assert [library.project_id for library in repository.find_all()] == [PROJECT_ID]

    def test_a_legacy_library_stays_unassigned(self, repository) -> None:
        saved = repository.save(asset=DocumentLibrary.create(name="Legacy Library"))

        assert repository.find_by_id(asset_id=saved.asset_id).project_id is None

    def test_updating_a_library_keeps_its_project(self, repository) -> None:
        saved = repository.save(asset=DocumentLibrary.create(name="Assigned Library", project_id=PROJECT_ID))
        saved.description = "changed"

        repository.update(asset=saved)

        reloaded = repository.find_by_id(asset_id=saved.asset_id)
        assert (reloaded.description, reloaded.project_id) == ("changed", PROJECT_ID)
