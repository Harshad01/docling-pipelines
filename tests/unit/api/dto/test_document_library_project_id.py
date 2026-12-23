# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""project_id on the document library DTOs and mapper."""

import pytest
from pydantic import ValidationError

from docpipe.api.dto.document_library_dto import (
    DocumentLibrary as DocumentLibraryResponse,
)
from docpipe.api.dto.document_library_dto import DocumentLibraryPrototype
from docpipe.api.dto.document_library_mapper import DocumentLibraryMapper
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary

PROJECT_ID = "cccccccc-0000-0000-0000-000000000003"


class TestPrototype:
    def test_project_is_optional(self) -> None:
        assert DocumentLibraryPrototype(name="Plain Library").project_id is None

    def test_a_uuid_project_is_accepted(self) -> None:
        assert DocumentLibraryPrototype(name="Assigned Library", project_id=PROJECT_ID).project_id == PROJECT_ID

    @pytest.mark.parametrize("value", ["not-a-uuid", "", PROJECT_ID + "0", 7])
    def test_a_malformed_project_is_rejected(self, value: object) -> None:
        with pytest.raises(ValidationError):
            DocumentLibraryPrototype(name="Assigned Library", project_id=value)  # type: ignore[arg-type]


class TestMapper:
    def test_create_request_carries_the_project_to_the_domain(self) -> None:
        dto = DocumentLibraryPrototype(name="Assigned Library", project_id=PROJECT_ID)

        assert DocumentLibraryMapper.create_request_to_domain(dto=dto).project_id == PROJECT_ID

    def test_responses_expose_the_project(self) -> None:
        library = DocumentLibrary.create(name="Assigned Library", project_id=PROJECT_ID)

        plain = DocumentLibraryMapper.domain_to_response(domain=library)
        with_sets = DocumentLibraryMapper.domain_to_response_with_document_sets(domain=library)

        assert plain.project_id == PROJECT_ID
        assert with_sets.project_id == PROJECT_ID

    def test_a_legacy_library_serializes_a_null_project(self) -> None:
        response = DocumentLibraryMapper.domain_to_response(domain=DocumentLibrary.create(name="Legacy Library"))

        assert response.model_dump()["project_id"] is None
        assert isinstance(response, DocumentLibraryResponse)
