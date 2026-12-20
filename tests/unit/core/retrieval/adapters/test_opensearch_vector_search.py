# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the OpenSearch vector search adapter. The client is a fake, so nothing leaves the process."""

from unittest.mock import MagicMock, patch

import pytest

from docpipe.core.retrieval.adapters.opensearch_vector_search import OpenSearchVectorSearch
from docpipe.core.retrieval.domain.agent_run import VectorHit
from docpipe.core.retrieval.domain.vector_search import VectorSearchTarget
from tests.unit.core.retrieval.vector_fakes import CALLER, LOCAL_PRINCIPAL

CLIENT_CLASS = "docpipe.core.retrieval.adapters.opensearch_vector_search.OpenSearchClient"


def target(*, acl_field: str | None = "allowed_users") -> VectorSearchTarget:
    return VectorSearchTarget(
        set_id="set-1",
        provider="opensearch",
        index_name="index-1",
        connection={"host": "search.internal", "port": "9201", "username": "u", "password": "p", "use_ssl": False},
        document_id_field="doc",
        text_field="body",
        vector_field="knn_vec",
        acl_field=acl_field,
        embedding_provider="litellm",
        embedding_model_id="embed-1",
    )


def run_search(*, rows=(), acl_field="allowed_users", caller=CALLER, error: Exception | None = None):
    """Run one search against a fake client and return (hits, sent request body, client class mock)."""
    opensearch = MagicMock()
    opensearch.search.side_effect = error
    opensearch.search.return_value = {"hits": {"hits": list(rows)}}
    with patch(CLIENT_CLASS) as client_class:
        client_class.return_value.get_client.return_value = opensearch
        subject = OpenSearchVectorSearch(reserved_principals=frozenset({LOCAL_PRINCIPAL}))
        try:
            hits = subject.search(
                target=target(acl_field=acl_field),
                query_vector=[0.1, 0.2],
                limit=4,
                caller=caller,
                timeout_seconds=2.2,
            )
        except Exception:
            hits = None
    body = opensearch.search.call_args.kwargs["body"] if opensearch.search.called else None
    return hits, body, client_class


def row(*, source: dict, score: float | None = 1.5) -> dict:
    return {"_source": source, "_score": score}


def test_a_protected_search_puts_the_users_filter_inside_the_knn_clause():
    _, body, _ = run_search(acl_field="allowed_users")

    assert body["query"]["knn"]["knn_vec"] == {
        "vector": [0.1, 0.2],
        "k": 4,
        "filter": {"term": {"allowed_users": CALLER}},
    }
    assert body["size"] == 4
    assert body["_source"] == ["doc", "body"]


def test_an_unprotected_search_has_no_filter():
    _, body, _ = run_search(acl_field=None)

    assert "filter" not in body["query"]["knn"]["knn_vec"]


def test_a_reserved_principal_matches_nothing_on_a_protected_store():
    _, body, _ = run_search(caller=LOCAL_PRINCIPAL)

    assert body["query"]["knn"]["knn_vec"]["filter"] == {"bool": {"must_not": [{"match_all": {}}]}}


def test_a_reserved_principal_still_searches_an_unprotected_store():
    _, body, _ = run_search(acl_field=None, caller=LOCAL_PRINCIPAL)

    assert "filter" not in body["query"]["knn"]["knn_vec"]


def test_rows_become_hits_and_rows_without_a_document_id_are_dropped():
    hits, _, _ = run_search(
        rows=[
            row(source={"doc": "d1", "body": "first"}, score=2.0),
            row(source={"body": "orphan"}),
            row(source={"doc": "", "body": "blank"}),
            row(source={"doc": "d2"}, score=None),
        ]
    )

    assert hits == [
        VectorHit(document_id="d1", text="first", score=2.0),
        VectorHit(document_id="d2", text=None, score=0.0),
    ]


def test_connection_settings_open_the_client_and_the_timeout_rounds_up():
    _, _, client_class = run_search()

    arguments = client_class.call_args.kwargs
    assert (arguments["host"], arguments["port"], arguments["use_ssl"], arguments["timeout"]) == (
        "search.internal",
        9201,
        False,
        3,
    )


def test_the_client_is_closed_even_when_the_search_fails():
    hits, _, client_class = run_search(error=RuntimeError("down"))

    assert hits is None
    client_class.return_value.close.assert_called_once()


@pytest.mark.parametrize("attribute", ["supports_acl_filter"])
def test_the_adapter_declares_that_it_filters_by_user(attribute):
    assert getattr(OpenSearchVectorSearch, attribute) is True
