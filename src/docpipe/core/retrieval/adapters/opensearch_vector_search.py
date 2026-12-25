# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""OpenSearch k-NN search for the baseline ``vector_search`` tool."""

import math
from collections.abc import Sequence
from typing import Any, ClassVar

from opensearchpy import OpenSearch, RequestsHttpConnection

from docpipe.core.retrieval.domain.agent_run import VectorHit
from docpipe.core.retrieval.domain.vector_search import VectorSearchPort, VectorSearchTarget
from docpipe.integrations.secrets.registry import register_secret

_MATCH_NOTHING: dict[str, Any] = {"bool": {"must_not": [{"match_all": {}}]}}


class OpenSearchVectorSearch(VectorSearchPort):
    """Dense k-NN search with the caller's access check inside the k-NN clause.

    Connection settings use the keys of the ``opensearch`` vectordb provider: ``host``, ``port``,
    ``username``, ``password``, ``use_ssl`` and ``verify_certs``. The sparse field is not used.
    """

    provider: ClassVar[str] = "opensearch"
    supports_acl_filter: ClassVar[bool] = True

    def __init__(self, *, reserved_principals: frozenset[str]) -> None:
        self._reserved_principals = reserved_principals

    def search(
        self,
        *,
        target: VectorSearchTarget,
        query_vector: Sequence[float],
        limit: int,
        caller: str,
        timeout_seconds: float,
        query_text: str = "",
        document_id: str | None = None,
    ) -> list[VectorHit]:
        """Return the best ``limit`` rows the caller may read, as hits."""
        knn: dict[str, Any] = {"vector": list(query_vector), "k": limit}
        client = self._open_client(target=target, timeout_seconds=timeout_seconds)
        try:
            # The filters sit inside the k-NN clause, so ``k`` counts only rows the caller may read and asked for.
            filters = []
            if target.acl_field is not None:
                filters.append(self._acl_filter(acl_field=target.acl_field, caller=caller))
            if document_id is not None:
                exact_field = self._exact_id_field(client=client, target=target, timeout_seconds=timeout_seconds)
                filters.append({"term": {exact_field: document_id}})
            if filters:
                knn["filter"] = filters[0] if len(filters) == 1 else {"bool": {"filter": filters}}
            body = {
                "size": limit,
                "_source": target.output_fields,
                "query": {"knn": {target.vector_field: knn}},
            }
            response = client.search(index=target.index_name, body=body, request_timeout=timeout_seconds)
        finally:
            client.close()
        hits = self._to_hits(response=response, target=target)
        return [hit for hit in hits if document_id is None or hit.document_id == document_id]

    def _acl_filter(self, *, acl_field: str, caller: str) -> dict[str, Any]:
        """A reserved principal matches nothing, even a row that lists it."""
        if caller in self._reserved_principals:
            return _MATCH_NOTHING
        return {"term": {acl_field: caller}}

    @staticmethod
    def _exact_id_field(*, client: OpenSearch, target: VectorSearchTarget, timeout_seconds: float) -> str:
        """The field that holds the whole document ID: the ``keyword`` part of a text field, or the field itself.

        The index is asked, because a k-NN filter fails on a field that does not exist, and a text field on its own
        also matches longer IDs, whose passages would take the places of the right ones.
        """
        keyword = f"{target.document_id_field}.keyword"
        found = client.indices.get_field_mapping(
            fields=keyword, index=target.index_name, request_timeout=timeout_seconds
        )
        return keyword if any(index.get("mappings") for index in found.values()) else target.document_id_field

    @staticmethod
    def _open_client(*, target: VectorSearchTarget, timeout_seconds: float) -> OpenSearch:
        """Build the client here and not with ``OpenSearchClient``, which logs the host at INFO on every connect.

        ``max_retries=0`` makes one tool call one request; the tool deadline bounds the wait.
        """
        settings = target.connection
        username, password = settings.get("username"), settings.get("password")
        credentials = (username, password) if username and password else None
        if credentials is not None:
            # The Basic header is the base64 of this string, which the registry derives.
            register_secret(value=f"{username}:{password}")
        return OpenSearch(
            hosts=[{"host": settings.get("host", "localhost"), "port": int(settings.get("port", 9200))}],
            http_auth=credentials,
            use_ssl=bool(settings.get("use_ssl", True)),
            verify_certs=bool(settings.get("verify_certs", True)),
            connection_class=RequestsHttpConnection,
            timeout=max(1, math.ceil(timeout_seconds)),
            max_retries=0,
        )

    @staticmethod
    def _to_hits(*, response: dict[str, Any], target: VectorSearchTarget) -> list[VectorHit]:
        """Keep rows that carry a document ID; a row without one cannot be cited."""
        hits = []
        for row in response.get("hits", {}).get("hits", []):
            source = row.get("_source") or {}
            document_id = source.get(target.document_id_field)
            if not isinstance(document_id, str) or not document_id:
                continue
            text = source.get(target.text_field)
            name = source.get(target.name_field) if target.name_field else None
            hits.append(
                VectorHit(
                    document_id=document_id,
                    text=text if isinstance(text, str) else None,
                    score=float(row.get("_score") or 0.0),
                    document_name=name if isinstance(name, str) and name else None,
                )
            )
        return hits
