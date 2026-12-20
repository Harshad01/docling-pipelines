# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""OpenSearch k-NN search for the baseline ``vector_search`` tool."""

import math
from collections.abc import Sequence
from typing import Any, ClassVar

from docpipe.core.operators.vectordb.adapters.outbound.opensearch.client import OpenSearchClient
from docpipe.core.retrieval.domain.agent_run import VectorHit
from docpipe.core.retrieval.domain.vector_search import VectorSearchPort, VectorSearchTarget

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
    ) -> list[VectorHit]:
        """Return the best ``limit`` rows the caller may read, as hits."""
        knn: dict[str, Any] = {"vector": list(query_vector), "k": limit}
        if target.acl_field is not None:
            # The filter sits inside the k-NN clause, so ``k`` counts only rows the caller may read.
            knn["filter"] = self._acl_filter(acl_field=target.acl_field, caller=caller)
        body = {
            "size": limit,
            "_source": [target.document_id_field, target.text_field],
            "query": {"knn": {target.vector_field: knn}},
        }
        client = self._open_client(target=target, timeout_seconds=timeout_seconds)
        try:
            response = client.get_client().search(index=target.index_name, body=body, request_timeout=timeout_seconds)
        finally:
            client.close()
        return self._to_hits(response=response, target=target)

    def _acl_filter(self, *, acl_field: str, caller: str) -> dict[str, Any]:
        """A reserved principal matches nothing, even a row that lists it."""
        if caller in self._reserved_principals:
            return _MATCH_NOTHING
        return {"term": {acl_field: caller}}

    @staticmethod
    def _open_client(*, target: VectorSearchTarget, timeout_seconds: float) -> OpenSearchClient:
        settings = target.connection
        return OpenSearchClient(
            host=settings.get("host", "localhost"),
            port=int(settings.get("port", 9200)),
            username=settings.get("username"),
            password=settings.get("password"),
            use_ssl=bool(settings.get("use_ssl", True)),
            verify_certs=bool(settings.get("verify_certs", True)),
            timeout=max(1, math.ceil(timeout_seconds)),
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
            hits.append(
                VectorHit(
                    document_id=document_id,
                    text=text if isinstance(text, str) else None,
                    score=float(row.get("_score") or 0.0),
                )
            )
        return hits
