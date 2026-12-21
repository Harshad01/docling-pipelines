# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Builders shared by the tests of project-scoped document libraries and document sets.

They create real projects, flows and document sets on real storage, so a test reads the set-to-project
association the same way production does.
"""

from pathlib import Path

from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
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
from docpipe.storage.duck_db import DuckDBKeyValueStorage

UNKNOWN = "99999999-9999-4999-8999-999999999999"


def duckdb_repository(root: Path, *, asset_type: type, name: str) -> DuckDBAssetRepository:
    database_path = str(root / f"{name}.duckdb")
    return DuckDBAssetRepository(
        asset_type=asset_type,
        key_value_storage=DuckDBKeyValueStorage(database_path=database_path),
        database_path=database_path,
    )


def make_project(repository: LocalProjectRepository, *, name: str) -> str:
    return repository.save(project=Project(name=name)).project_id


def make_set(
    repository: DuckDBAssetRepository, flows: LocalAssetRepository, *, name: str, project_id: str | None = None
) -> str:
    """Save a set; with a project, its card records a run of a flow that lives in that project."""
    project_ids = [] if project_id is None else [project_id]
    return make_set_in_projects(repository, flows, name=name, project_ids=project_ids)


def make_set_in_projects(
    repository: DuckDBAssetRepository, flows: LocalAssetRepository, *, name: str, project_ids: list[str]
) -> str:
    """Save a set whose card records a run of one flow per project, so the set belongs to each of them."""
    card = None
    if project_ids:
        card_flows = []
        for index, project_id in enumerate(project_ids):
            flow = flows.save(
                asset=Flow(name=f"{name} flow {index}", definition={"doc_type": "pipeline"}, container_id=project_id)
            )
            details = DataCardFlowDetails(id=flow.asset_id, jobs=[DataCardJob(id="job", runs=[DataCardRun(id="run")])])
            card_flows.append(DataCardFlow(type="docpipe_flow", details=details))
        card = DataCard(flows=card_flows)
    saved = repository.save(asset=DocumentSet(name=name, data_card=card))
    assert saved.asset_id is not None
    return saved.asset_id
