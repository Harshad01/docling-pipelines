# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Contract fixtures for the document library pages.

The fixtures hold the response shapes the pages depend on: the data card, the flat set derivatives and the
agent answers. Each one must load through the existing DTO and serialize back to exactly the same JSON, so a
renamed, dropped or added field fails here before it reaches the pages.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from docpipe.api.dto.data_card_dto import DataCardResponse
from docpipe.api.dto.derivative_dto import DocumentSetDerivativesResponse
from docpipe.api.dto.retrieval_dto import AgentSearchRequest, AgentSearchResponse

FIXTURE_DIR = Path(__file__).parents[3] / "fixtures" / "document_library_pages"


def _load(*, name: str) -> dict[str, Any]:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("name", "model"),
    [
        ("data_card.json", DataCardResponse),
        ("set_derivatives.json", DocumentSetDerivativesResponse),
        ("agent_graph_only.json", AgentSearchResponse),
        ("agent_mixed_partial.json", AgentSearchResponse),
    ],
)
def test_fixture_round_trips_without_renaming(name: str, model: type[BaseModel]) -> None:
    payload = _load(name=name)

    assert model.model_validate(payload).model_dump(mode="json") == payload


def test_set_derivatives_keep_flat_vector_and_graph_identity() -> None:
    derivatives = DocumentSetDerivativesResponse.model_validate(_load(name="set_derivatives.json"))

    vector = derivatives.vector_stores[0]
    assert (vector.provider, vector.connection, vector.path) == ("opensearch", None, "support_v1")
    named, unlabeled = derivatives.graph_stores
    assert (named.backend, named.connection, named.namespace) == ("neo4j", "neo4j-prod", "contracts")
    assert named.extraction is not None and named.resolution.embedding is not None
    assert unlabeled.connection is None and unlabeled.extraction is None
    assert unlabeled.resolution.embedding is None and unlabeled.retrievable is False


def test_graph_only_answer_has_evidence_with_unknown_pages_and_no_vector_results() -> None:
    answer = AgentSearchResponse.model_validate(_load(name="agent_graph_only.json"))

    assert answer.results == []
    assert answer.additional_info.graph_evidence is not None
    assert answer.additional_info.graph_evidence[0]["evidence"][0]["pages"] is None
    coverage = answer.additional_info.graph_coverage
    assert coverage is not None
    assert (coverage["incomplete"], coverage["reasons"]) == (False, [])


def test_mixed_answer_is_partial_with_vector_hits_and_incomplete_graph_coverage() -> None:
    answer = AgentSearchResponse.model_validate(_load(name="agent_mixed_partial.json"))

    assert answer.status == "partial"
    assert answer.results[0].data[0].document_id == "doc-supplier-agreement"
    assert answer.additional_info.graph_evidence == []
    assert answer.additional_info.graph_coverage is not None
    assert answer.additional_info.graph_coverage["reasons"] == ["fanout_limit"]


def test_agent_request_uses_the_library_identifier_field() -> None:
    request = AgentSearchRequest.model_validate({"document_library_id": "lib-1", "query": "renewal date"})

    assert request.document_library_id == "lib-1"
