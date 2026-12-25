# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from pymilvus.exceptions import MilvusException

from docpipe.core.retrieval.adapters import milvus_vector_search
from docpipe.core.retrieval.domain.agent_run import VectorHit
from docpipe.core.retrieval.domain.vector_search import VectorSearchTarget


@pytest.fixture
def connection(monkeypatch):
    client = MagicMock()
    client.list_indexes.return_value = ["embedding_index"]
    client.describe_index.return_value = {"metric_type": "L2"}
    client.search.return_value = [
        [
            {"distance": 0.0, "entity": {"doc": "a", "body": "invoice"}},
            {"distance": 3.0, "entity": {"doc": "b"}},
            {"id": "not-a-document-id", "distance": 4.0, "entity": {}},
        ]
    ]
    handle = MagicMock()
    handle.connect.return_value = client
    factory = MagicMock(return_value=handle)
    monkeypatch.setattr(milvus_vector_search, "MilvusClient", factory)
    return factory, handle, client


NAMES = {"a": "acme_q4.pdf", "b": "", "c": None}


def search(*, sparse_field=None, acl_field=None, document_id=None, name_field=None):
    target = VectorSearchTarget(
        set_id="invoice-set",
        provider="milvus",
        index_name="invoices",
        connection={"host": "localhost", "database": "validation"},
        document_id_field="doc",
        text_field="body",
        vector_field="embedding",
        acl_field=None,
        embedding_provider="litellm",
        embedding_model_id="embedding-model",
    )
    return milvus_vector_search.MilvusVectorSearch().search(
        target=replace(target, sparse_field=sparse_field, acl_field=acl_field, name_field=name_field),
        query_vector=[1.0, 0.0],
        query_text="bill total",
        limit=5,
        caller="reader",
        timeout_seconds=5,
        document_id=document_id,
    )


def test_dense_search_uses_mapped_fields_and_index_metric(connection):
    factory, handle, client = connection
    assert search() == [
        VectorHit(document_id="a", text="invoice", score=1.0),
        VectorHit(document_id="b", text=None, score=0.25),
    ]
    assert factory.call_args.kwargs["database"] == "validation"
    assert client.list_indexes.call_args.kwargs["field_name"] == "embedding"
    query = client.search.call_args.kwargs
    assert query["collection_name"] == "invoices"
    assert query["anns_field"] == "embedding"
    assert query["output_fields"] == ["doc", "body"]
    assert query["search_params"] == {"metric_type": "L2"}
    handle.close.assert_called_once()


@pytest.mark.parametrize("sparse_field", [None, "keywords"])
def test_a_mapped_name_column_is_read_with_the_passage(connection, sparse_field):
    _, _, client = connection
    client.describe_collection.return_value = {"fields": [{"name": "title"}]}
    call = client.search if sparse_field is None else client.hybrid_search
    call.return_value = [
        [{"distance": 0.5, "entity": {"doc": key, "body": "revenue", "title": name}} for key, name in NAMES.items()]
    ]

    hits = search(sparse_field=sparse_field, name_field="title")

    assert call.call_args.kwargs["output_fields"] == ["doc", "body", "title"]
    assert [hit.document_name for hit in hits] == ["acme_q4.pdf", None, None]


def test_a_name_column_that_the_collection_lacks_is_not_asked_for(connection):
    _, _, client = connection
    client.describe_collection.return_value = {"fields": [{"name": "doc"}, {"name": "body"}]}

    hits = search(name_field="title")

    assert client.search.call_args.kwargs["output_fields"] == ["doc", "body"]
    assert [hit.document_id for hit in hits] == ["a", "b"]


def test_a_failed_look_at_the_collection_costs_only_the_name(connection):
    _, _, client = connection
    client.describe_collection.side_effect = MilvusException(message="no permission")

    hits = search(name_field="title")

    assert client.search.call_args.kwargs["output_fields"] == ["doc", "body"]
    assert [hit.document_id for hit in hits] == ["a", "b"]


def test_sparse_field_uses_dense_and_bm25_with_rrf(connection):
    _, handle, client = connection
    client.hybrid_search.return_value = [[{"distance": 0.031, "entity": {"doc": "a", "body": "invoice"}}]]
    assert search(sparse_field="keywords") == [VectorHit(document_id="a", text="invoice", score=0.031)]
    query = client.hybrid_search.call_args.kwargs
    assert isinstance(query["ranker"], milvus_vector_search.RRFRanker)
    assert [(req.anns_field, req.data, req.param) for req in query["reqs"]] == [
        ("embedding", [[1.0, 0.0]], {"metric_type": "L2"}),
        ("keywords", ["bill total"], {"metric_type": "BM25"}),
    ]
    client.search.assert_not_called()
    handle.close.assert_called_once()


def test_hybrid_failure_reuses_dense_query(connection):
    _, handle, client = connection
    client.hybrid_search.side_effect = MilvusException(message="missing sparse index")
    assert [hit.document_id for hit in search(sparse_field="missing")] == ["a", "b"]
    client.search.assert_called_once()
    handle.close.assert_called_once()


def test_protected_target_never_connects(connection):
    factory, _, _ = connection
    with pytest.raises(ValueError, match="row ACLs"):
        search(acl_field="allowed_users")
    factory.assert_not_called()


def test_a_document_limit_is_part_of_the_dense_query(connection):
    _, _, client = connection

    search(document_id='a" or doc != "')

    assert client.search.call_args.kwargs["filter"] == 'doc == "a\\" or doc != \\""'


def test_a_document_limit_is_part_of_both_hybrid_queries(connection):
    _, _, client = connection
    client.hybrid_search.return_value = [[]]

    search(sparse_field="sparse", document_id="a")

    assert [request.expr for request in client.hybrid_search.call_args.kwargs["reqs"]] == ['doc == "a"'] * 2
