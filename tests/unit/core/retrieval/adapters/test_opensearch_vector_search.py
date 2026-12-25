# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the OpenSearch vector search adapter.

The real ``OpenSearch`` client is built (it does not connect on its own) and its ``search`` and ``close`` methods
are patched, so the connection settings and the transport retry setting are checked and nothing leaves the process.
"""

import logging
from typing import Any
from unittest.mock import patch

import pytest
from opensearchpy import OpenSearch
from opensearchpy.client.indices import IndicesClient

from docpipe.core.retrieval.adapters.opensearch_vector_search import OpenSearchVectorSearch
from docpipe.core.retrieval.domain.agent_run import VectorHit
from docpipe.core.retrieval.domain.vector_search import VectorSearchTarget
from tests.unit.core.retrieval.vector_fakes import CALLER, LOCAL_PRINCIPAL


def target(*, acl_field: str | None = "allowed_users", name_field: str | None = None) -> VectorSearchTarget:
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
        name_field=name_field,
    )


class Search:
    """What one search did: its result, the request it sent and the client that sent it."""

    def __init__(self, *, hits) -> None:
        self.hits = hits
        self.client: Any = None
        self.body: Any = None
        self.closed = False


def run_search(
    *,
    rows=(),
    acl_field="allowed_users",
    caller=CALLER,
    error: Exception | None = None,
    document_id=None,
    mapping=None,
    name_field=None,
) -> Search:
    search = Search(hits=None)

    def fake_search(client, *, body, **_options):
        search.client, search.body = client, body
        if error is not None:
            raise error
        return {"hits": {"hits": list(rows)}}

    def fake_close(_client):
        search.closed = True

    def fake_mapping(_client, *, fields, **_options):
        return {"index-1": {"mappings": {fields: mapping} if mapping else {}}}

    with (
        patch.object(OpenSearch, "search", fake_search),
        patch.object(OpenSearch, "close", fake_close),
        patch.object(IndicesClient, "get_field_mapping", fake_mapping),
    ):
        subject = OpenSearchVectorSearch(reserved_principals=frozenset({LOCAL_PRINCIPAL}))
        try:
            search.hits = subject.search(
                target=target(acl_field=acl_field, name_field=name_field),
                query_vector=[0.1, 0.2],
                limit=4,
                caller=caller,
                timeout_seconds=2.2,
                document_id=document_id,
            )
        except Exception:
            search.hits = None
    return search


def row(*, source: dict, score: float | None = 1.5) -> dict:
    return {"_source": source, "_score": score}


def test_a_protected_search_puts_the_users_filter_inside_the_knn_clause():
    search = run_search(acl_field="allowed_users")

    assert search.body["query"]["knn"]["knn_vec"] == {
        "vector": [0.1, 0.2],
        "k": 4,
        "filter": {"term": {"allowed_users": CALLER}},
    }
    assert search.body["size"] == 4
    assert search.body["_source"] == ["doc", "body"]


def test_an_unprotected_search_has_no_filter():
    search = run_search(acl_field=None)

    assert "filter" not in search.body["query"]["knn"]["knn_vec"]


def test_a_reserved_principal_matches_nothing_on_a_protected_store():
    search = run_search(caller=LOCAL_PRINCIPAL)

    assert search.body["query"]["knn"]["knn_vec"]["filter"] == {"bool": {"must_not": [{"match_all": {}}]}}


def test_a_reserved_principal_still_searches_an_unprotected_store():
    search = run_search(acl_field=None, caller=LOCAL_PRINCIPAL)

    assert "filter" not in search.body["query"]["knn"]["knn_vec"]


def test_a_mapped_name_field_is_read_with_the_passage():
    names = {"d1": "acme_q4.pdf", "d2": "", "d3": None}

    search = run_search(name_field="title", rows=[row(source={"doc": key, "title": names[key]}) for key in names])

    assert search.body["_source"] == ["doc", "body", "title"]
    assert [hit.document_name for hit in search.hits] == ["acme_q4.pdf", None, None]


def test_rows_become_hits_and_rows_without_a_document_id_are_dropped():
    search = run_search(
        rows=[
            row(source={"doc": "d1", "body": "first"}, score=2.0),
            row(source={"body": "orphan"}),
            row(source={"doc": "", "body": "blank"}),
            row(source={"doc": "d2"}, score=None),
        ]
    )

    assert search.hits == [
        VectorHit(document_id="d1", text="first", score=2.0),
        VectorHit(document_id="d2", text=None, score=0.0),
    ]


def test_the_client_takes_the_connection_settings_and_the_timeout_rounds_up():
    transport = run_search().client.transport

    connection = transport.hosts[0]
    assert (connection["host"], connection["port"], transport.kwargs["timeout"]) == ("search.internal", 9201, 3)


def test_one_search_is_one_request_with_no_transport_retry():
    assert run_search().client.transport.max_retries == 0


def test_the_client_is_closed_even_when_the_search_fails():
    search = run_search(error=RuntimeError("down"))

    assert search.hits is None
    assert search.closed is True


def test_the_store_host_is_not_logged(caplog):
    with caplog.at_level(logging.DEBUG):
        run_search()

    assert "search.internal" not in "\n".join(record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("attribute", ["supports_acl_filter"])
def test_the_adapter_declares_that_it_filters_by_user(attribute):
    assert getattr(OpenSearchVectorSearch, attribute) is True


@pytest.mark.parametrize(("mapping", "field"), [({"type": "keyword"}, "doc.keyword"), (None, "doc")])
def test_a_document_limit_joins_the_users_filter_on_the_exact_field(mapping, field):
    rows = [row(source={"doc": "report-1", "body": "a"}), row(source={"doc": "report-1-annex", "body": "b"})]

    search = run_search(rows=rows, document_id="report-1", mapping=mapping)

    assert search.body["query"]["knn"]["knn_vec"]["filter"] == {
        "bool": {"filter": [{"term": {"allowed_users": CALLER}}, {"term": {field: "report-1"}}]}
    }
    assert [hit.document_id for hit in search.hits] == ["report-1"]
