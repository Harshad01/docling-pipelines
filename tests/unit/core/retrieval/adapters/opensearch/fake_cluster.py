# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A fake OpenSearch cluster at the HTTP-client boundary.

``FakeCluster.client()`` returns a real ``opensearchpy.OpenSearch`` client whose connection class answers
``POST /<index>/_search`` from in-memory indices. Requests are serialised by the real client and recorded as
sent, so tests assert on the exact query body. Only a filter-context ``bool`` of ``term`` clauses is
understood; any other query shape fails the test, so a similarity or scored query cannot slip through.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from opensearchpy import OpenSearch
from opensearchpy.connection.base import Connection
from opensearchpy.exceptions import ConnectionError as OpenSearchConnectionError


@dataclass
class Index:
    """Field types as an index mapping documents them, and the stored rows."""

    mapping: dict[str, str]
    rows: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    url: str
    body: dict[str, Any]
    timeout: float | None


class FakeCluster:
    """In-memory indices plus the log of every HTTP request the client sent."""

    def __init__(self) -> None:
        self.indices: dict[str, Index] = {}
        self.requests: list[RecordedRequest] = []
        self.failure: str | None = None

    def client(self, **transport_options: Any) -> OpenSearch:
        """A client that never retries, unless a test overrides the transport options."""
        cluster = self
        options: dict[str, Any] = {"max_retries": 0, "retry_on_status": (), **transport_options}

        class _Connection(Connection):
            def perform_request(
                self,
                method: str,
                url: str,
                params: Any = None,
                body: Any = None,
                timeout: Any = None,
                ignore: Any = (),
                headers: Any = None,
            ) -> Any:
                return cluster.answer(method=method, url=url, body=body, timeout=timeout)

        return OpenSearch(hosts=[{"host": "fake-host", "port": 9200}], connection_class=_Connection, **options)

    def answer(self, *, method: str, url: str, body: Any, timeout: Any) -> tuple[int, dict[str, str], str]:
        parsed = json.loads(body) if body else {}
        self.requests.append(RecordedRequest(method=method, url=url, body=parsed, timeout=timeout))
        if self.failure is not None:
            raise OpenSearchConnectionError("N/A", self.failure, Exception(self.failure))
        index_name = url.removeprefix("/").removesuffix("/_search")
        index = self.indices[index_name]
        filters = _filters_of(query=parsed["query"])
        matched = [
            row for row in index.rows if all(_matches(index=index, row=row, clause=clause) for clause in filters)
        ]
        wanted = parsed["_source"]
        hits = [
            {"_index": index_name, "_source": {name: row[name] for name in wanted if name in row}} for row in matched
        ]
        payload = {"hits": {"total": {"value": len(hits)}, "hits": hits[: parsed["size"]]}}
        return 200, {"content-type": "application/json"}, json.dumps(payload)


def _filters_of(*, query: dict[str, Any]) -> list[dict[str, Any]]:
    assert set(query) == {"bool"}, "only a bool query is understood"
    assert set(query["bool"]) == {"filter"}, "a read must be filter-only: no must, should or scoring clauses"
    return query["bool"]["filter"]


def _matches(*, index: Index, row: dict[str, Any], clause: dict[str, Any]) -> bool:
    """Evaluate one ``term`` clause the way OpenSearch does for a keyword, numeric or analyzed text field."""
    assert set(clause) == {"term"}, "only term clauses are understood"
    ((field_name, value),) = clause["term"].items()
    field_type = index.mapping.get(field_name)
    if field_type is None or field_name not in row:
        return False
    stored = row[field_name]
    if field_type == "text":
        return value in re.findall(r"[a-z0-9]+", str(stored).lower())
    return value in stored if isinstance(stored, list) else stored == value
