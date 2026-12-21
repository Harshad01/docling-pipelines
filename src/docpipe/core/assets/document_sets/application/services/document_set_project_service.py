# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Application service that reads which projects a document set belongs to.

A document set has no project field. It belongs to the project of every live flow that its data card
records as a producer with at least one run, found through the flow's ``container_id``. The reading is
live: moving a producer to another project moves the set, and nothing is written back to the card.

A producer that cannot be resolved gives no project. That covers inline flows recorded by name, flow IDs
that no longer exist, flows with no recorded run and flows without a ``container_id``.
"""

from docpipe.core.assets.common.domain.ports.asset_repository import AssetRepository
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.assets.flows.domain.models.flow import Flow
from docpipe.core.projects.domain.ports.project_repository import ProjectRepository
from docpipe.exceptions.docpipe_exceptions import DocpipeException, ProjectNotFoundException
from docpipe.exceptions.error_codes import ErrorCode


class DocumentSetProjectService:
    """Answers project questions about document sets from their recorded producers."""

    def __init__(
        self,
        *,
        document_set_repository: AssetRepository[DocumentSet],
        flow_repository: AssetRepository[Flow],
        project_repository: ProjectRepository,
    ) -> None:
        """Initialize the service with the ports it reads.

        Args:
            document_set_repository: Repository of document sets and their data cards
            flow_repository: Repository of live flows, the source of each producer's project
            project_repository: Repository used to check that a requested project exists
        """
        self._document_sets = document_set_repository
        self._flows = flow_repository
        self._projects = project_repository

    def require_project(self, *, project_id: str) -> None:
        """Raise ProjectNotFoundException unless the project exists."""
        if not self._projects.exists(project_id=project_id):
            raise ProjectNotFoundException(project_id=project_id)

    def require_document_set(self, *, document_set_id: str) -> DocumentSet:
        """Return the document set, or raise a 404 DocpipeException when it does not exist."""
        document_set = self._document_sets.find_by_id(asset_id=document_set_id)
        if document_set is None:
            raise self._not_found(document_set_id=document_set_id)
        return document_set

    def producing_project_ids(self, *, document_set_id: str) -> set[str]:
        """Return the projects a document set belongs to.

        Raises:
            DocpipeException: With status 404 when the document set does not exist.
        """
        document_set = self.require_document_set(document_set_id=document_set_id)
        return self._project_ids(document_set=document_set, flow_projects=self._flow_projects())

    def list_document_sets(self, *, project_id: str, limit: int, offset: int) -> list[DocumentSet]:
        """Return one page of the document sets that belong to a project.

        The sets keep the order of the unfiltered listing (newest first). The project filter is applied
        before the page is cut, so the offset counts matching sets only.

        Raises:
            ProjectNotFoundException: If the project does not exist. Other sets are never returned instead.
        """
        self.require_project(project_id=project_id)
        flow_projects = self._flow_projects()
        matching = [
            document_set
            for document_set in self._document_sets.list_all()
            if project_id in self._project_ids(document_set=document_set, flow_projects=flow_projects)
        ]
        return matching[offset : offset + limit]

    def require_eligible(self, *, project_id: str, document_set_ids: list[str]) -> None:
        """Check that every document set belongs to the project, before anything is written.

        Raises:
            DocpipeException: With status 404 when a set does not exist, or 400 naming every set that
                does not belong to the project.
        """
        document_sets = [self.require_document_set(document_set_id=item) for item in document_set_ids]
        flow_projects = self._flow_projects()
        not_in_project = [
            document_set.asset_id
            for document_set in document_sets
            if project_id not in self._project_ids(document_set=document_set, flow_projects=flow_projects)
        ]
        if not_in_project:
            raise DocpipeException(
                "Document sets not produced in the library's project: "
                + ", ".join(str(item) for item in not_in_project),
                status_code=400,
                error_code=ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA,
            )

    @staticmethod
    def _not_found(*, document_set_id: str) -> DocpipeException:
        return DocpipeException(
            f"Document set '{document_set_id}' does not exist",
            status_code=404,
            error_code=ErrorCode.DOCUMENT_SET_NOT_FOUND,
        )

    @staticmethod
    def _project_ids(*, document_set: DocumentSet, flow_projects: dict[str, str]) -> set[str]:
        """Return the projects of the recorded producers of one set that still exist as flows."""
        card: DataCard | None = document_set.data_card
        if card is None:
            return set()
        project_ids: set[str] = set()
        for flow in card.flows:
            flow_id = flow.details.id
            has_run = any(job.runs for job in flow.details.jobs)
            if flow_id is not None and has_run and flow_id in flow_projects:
                project_ids.add(flow_projects[flow_id])
        return project_ids

    def _flow_projects(self) -> dict[str, str]:
        """Map each live flow ID to its project, for flows owned by a project that still exists.

        The flows are listed once instead of looked up by the IDs of the card, because an inline flow is
        recorded by name and must never be used as a storage key. A flow owned by a space, or by a
        project that was deleted, belongs to no project. A flow without a container kind still counts,
        as the project listing does.
        """
        existing_projects = {project.project_id for project in self._projects.find_all()}
        return {
            flow.asset_id: flow.container_id
            for flow in self._flows.find_all()
            if flow.asset_id and flow.container_id in existing_projects and flow.container_kind != "space"
        }
