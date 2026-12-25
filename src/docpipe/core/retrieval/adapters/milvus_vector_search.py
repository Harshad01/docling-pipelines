# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Search the dense and BM25 fields written by the Milvus vector store."""

import json
from collections.abc import Sequence
from dataclasses import replace
from typing import Any, ClassVar

from pymilvus import AnnSearchRequest, RRFRanker
from pymilvus.exceptions import MilvusException

from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.operators.vectordb.adapters.outbound.milvus.client import MilvusClient
from docpipe.core.retrieval.domain.agent_run import VectorHit
from docpipe.core.retrieval.domain.vector_search import VectorSearchPort, VectorSearchTarget


class MilvusVectorSearch(VectorSearchPort):
    """Read Milvus stores whose document sets do not require row ACLs."""

    provider: ClassVar[str] = "milvus"
    supports_acl_filter: ClassVar[bool] = False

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
        if target.acl_field is not None:
            msg = "Milvus retrieval does not support row ACLs"
            raise ValueError(msg)

        deadline = CallDeadline.start(remaining_seconds=timeout_seconds)
        settings = target.connection
        uri = settings.get("uri")
        connection = MilvusClient(
            host=settings.get("host", "localhost"),
            port=int(settings.get("port", 19530)),
            uri=uri,
            token=settings.get("token"),
            username=settings.get("username"),
            password=settings.get("password"),
            database=settings.get("database", "default"),
            timeout=self._remaining(deadline=deadline),
            auth_type=settings.get("auth_type") or ("uri" if uri else "standalone"),
            secure=bool(settings.get("secure", False)),
        )
        try:
            client = connection.connect()
            collection = target.index_name
            index, *_ = client.list_indexes(
                collection_name=collection, field_name=target.vector_field, timeout=self._remaining(deadline=deadline)
            )
            metric = client.describe_index(
                collection_name=collection, index_name=index, timeout=self._remaining(deadline=deadline)
            )["metric_type"]
            client.load_collection(collection_name=collection, timeout=self._remaining(deadline=deadline))
            target = self._with_known_name_field(client=client, target=target, deadline=deadline)
            vector = [list(query_vector)]
            search_params = {"metric_type": metric}
            # A JSON string is a valid Milvus string, so quotes in an ID cannot end the value.
            only_document = (
                ""
                if document_id is None
                else f"{target.document_id_field} == {json.dumps(document_id, ensure_ascii=False)}"
            )
            if target.sparse_field and query_text:
                try:
                    rows = client.hybrid_search(
                        collection_name=collection,
                        limit=limit,
                        output_fields=target.output_fields,
                        reqs=[
                            AnnSearchRequest(
                                data=vector,
                                anns_field=target.vector_field,
                                param=search_params,
                                limit=limit,
                                expr=only_document,
                            ),
                            AnnSearchRequest(
                                data=[query_text],
                                anns_field=target.sparse_field,
                                param={"metric_type": "BM25"},
                                limit=limit,
                                expr=only_document,
                            ),
                        ],
                        ranker=RRFRanker(),
                        timeout=self._remaining(deadline=deadline),
                    )
                except MilvusException:
                    # A broken sparse index can still serve dense results within the same deadline.
                    pass
                else:
                    return self._hits(target=target, rows=rows, l2=False)
            rows = client.search(
                collection_name=collection,
                filter=only_document,
                limit=limit,
                output_fields=target.output_fields,
                data=vector,
                anns_field=target.vector_field,
                search_params=search_params,
                timeout=self._remaining(deadline=deadline),
            )
            return self._hits(target=target, rows=rows, l2=metric == "L2")
        finally:
            connection.close()

    @classmethod
    def _with_known_name_field(
        cls, *, client: Any, target: VectorSearchTarget, deadline: CallDeadline
    ) -> VectorSearchTarget:
        """Drop a name field that the collection lacks, because Milvus refuses a search that asks for it."""
        if target.name_field is None:
            return target
        try:
            collection = client.describe_collection(
                collection_name=target.index_name, timeout=cls._remaining(deadline=deadline)
            )
        except MilvusException:
            # The name is an extra, so the search goes on without it.
            return replace(target, name_field=None)
        known = {field["name"] for field in collection["fields"]}
        if target.name_field in known or collection.get("enable_dynamic_field"):
            return target
        return replace(target, name_field=None)

    @staticmethod
    def _remaining(*, deadline: CallDeadline) -> float:
        remaining = deadline.remaining()
        if remaining <= 0:
            msg = "Milvus search deadline expired"
            raise TimeoutError(msg)
        return remaining

    @staticmethod
    def _hits(*, target: VectorSearchTarget, rows: list[list[dict]], l2: bool) -> list[VectorHit]:
        hits = []
        for row in rows[0] if rows else ():
            entity = row.get("entity") or {}
            document_id = entity.get(target.document_id_field)
            if not isinstance(document_id, str) or not document_id:
                continue
            text = entity.get(target.text_field)
            score = float(row["distance"])
            if l2:
                # Retrieval sorts stores by descending score; nearer L2 hits have a smaller distance.
                score = 1.0 / (1.0 + score)
            name = entity.get(target.name_field) if target.name_field else None
            hits.append(
                VectorHit(
                    document_id=document_id,
                    text=text if isinstance(text, str) else None,
                    score=score,
                    document_name=name if isinstance(name, str) and name else None,
                )
            )
        return hits
