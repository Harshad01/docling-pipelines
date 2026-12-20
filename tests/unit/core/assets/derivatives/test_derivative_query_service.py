# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DerivativeQueryService using an in-memory DataCardSourcePort."""

from datetime import UTC, datetime

import pytest

from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.domain.models.derivative import AclState, DerivativeConflict
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardGraphResolution,
    DataCardJob,
    DataCardOperator,
    DataCardRun,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from tests.unit.core.assets.derivatives.data_card_fixtures import FakeDataCardSource, card_with_graphs


def _card_with_store(path: str) -> DataCard:
    run = DataCardRun(
        id="r1",
        executed_at="2026-01-01T00:00:00Z",
        operators=[
            DataCardOperator(type="vectordb", derivative_store=DataCardDerivativeStore(name="opensearch", path=path))
        ],
    )
    return DataCard(
        propagate_source_acls=False,
        flows=[
            DataCardFlow(
                type="docpipe_flow", details=DataCardFlowDetails(id="f1", jobs=[DataCardJob(id="j1", runs=[run])])
            )
        ],
    )


def test_list_for_library_preserves_order_and_populates_fields() -> None:
    t1 = datetime(2026, 1, 1, tzinfo=UTC)
    t2 = datetime(2026, 1, 2, tzinfo=UTC)
    source = FakeDataCardSource(
        cards={"set-b": _card_with_store("idx-b"), "set-a": _card_with_store("idx-a"), "set-c": None},
        updated_at={"set-b": t2, "set-a": t1, "set-c": None},
        libraries={"lib-1": ["set-b", "set-c", "set-a"]},
    )
    service = DerivativeQueryService(source=source)

    results = service.list_for_library(library_id="lib-1")

    assert [item.document_set_id for item in results] == ["set-b", "set-c", "set-a"]
    assert [item.updated_at for item in results] == [t2, None, t1]
    assert [item.vector_stores[0].path if item.vector_stores else None for item in results] == ["idx-b", None, "idx-a"]
    assert results[1].acl_state is AclState.UNKNOWN
    assert results[1].acl_protected is True


def test_get_for_unknown_document_set_raises_404() -> None:
    service = DerivativeQueryService(source=FakeDataCardSource(cards={}, updated_at={}, libraries={}))

    with pytest.raises(DocpipeException) as exc_info:
        service.get_for_document_set(document_set_id="missing")

    assert exc_info.value.status_code == 404
    assert exc_info.value.error_code == ErrorCode.DOCUMENT_SET_NOT_FOUND


def test_list_for_unknown_library_raises_404() -> None:
    service = DerivativeQueryService(source=FakeDataCardSource(cards={}, updated_at={}, libraries={}))

    with pytest.raises(DocpipeException) as exc_info:
        service.list_for_library(library_id="missing")

    assert exc_info.value.status_code == 404
    assert exc_info.value.error_code == ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND


_TWO_TARGETS = (("neo4j", "lib-a", "ns_a"), ("neo4j", "lib-b", "ns_b"))


def _card_with_default_spellings() -> DataCard:
    """One namespace written with a null connection at 0.88, then with an explicit default at 0.90."""
    card = card_with_graphs(("neo4j", None, "ns_a"))
    newer = card_with_graphs(("neo4j", "default", "ns_a"))
    newer_run = newer.flows[0].details.jobs[0].runs[0]
    newer_run.executed_at = "2026-01-02T00:00:00Z"
    newer_run.operators[0].derivative_store.resolution = DataCardGraphResolution(merge_above=0.9)
    card.flows.append(newer.flows[0])
    return card


def _graph_service(*, card: DataCard, libraries: dict[str, list[str]]) -> DerivativeQueryService:
    source = FakeDataCardSource(cards={"set-s": card}, updated_at={"set-s": None}, libraries=libraries)
    return DerivativeQueryService(source=source)


class TestSharedSetGraphAmbiguity:
    """Library listing withholds graph targets it cannot attribute to one library."""

    def test_shared_set_with_two_targets_is_withheld_for_both_libraries(self) -> None:
        service = _graph_service(
            card=card_with_graphs(*_TWO_TARGETS), libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]}
        )

        for library_id in ("lib-1", "lib-2"):
            (derivative,) = service.list_for_library(library_id=library_id)

            assert derivative.graph_stores == []
            assert derivative.conflicts == [DerivativeConflict(provider="neo4j", kind="ambiguous_library_target")]

    def test_one_conflict_per_backend_of_withheld_targets(self) -> None:
        targets = (*_TWO_TARGETS, ("file", None, "ns_c"))
        service = _graph_service(card=card_with_graphs(*targets), libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]})

        (derivative,) = service.list_for_library(library_id="lib-1")

        assert sorted(conflict.provider for conflict in derivative.conflicts) == ["file", "neo4j"]

    def test_set_level_resolution_still_returns_every_target(self) -> None:
        service = _graph_service(
            card=card_with_graphs(*_TWO_TARGETS), libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]}
        )

        derivative = service.get_for_document_set(document_set_id="set-s")

        assert sorted(store.namespace for store in derivative.graph_stores) == ["ns_a", "ns_b"]
        assert derivative.conflicts == []

    def test_shared_set_with_one_target_is_returned_normally(self) -> None:
        service = _graph_service(
            card=card_with_graphs(_TWO_TARGETS[0]), libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]}
        )

        (derivative,) = service.list_for_library(library_id="lib-1")

        assert [store.namespace for store in derivative.graph_stores] == ["ns_a"]
        assert derivative.conflicts == []

    def test_default_connection_spellings_are_one_library_target_but_two_set_entries(self) -> None:
        service = _graph_service(
            card=_card_with_default_spellings(), libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]}
        )

        (library_view,) = service.list_for_library(library_id="lib-1")
        set_view = service.get_for_document_set(document_set_id="set-s")

        assert {s.connection: s.resolution.merge_above for s in library_view.graph_stores} == {"default": 0.9}
        assert library_view.conflicts == [DerivativeConflict(provider="neo4j", kind="resolution_threshold")]
        assert {s.connection: s.resolution.merge_above for s in set_view.graph_stores} == {None: 0.88, "default": 0.9}
        assert set_view.conflicts == []

    def test_non_shared_set_with_two_targets_returns_both(self) -> None:
        service = _graph_service(card=card_with_graphs(*_TWO_TARGETS), libraries={"lib-1": ["set-s"], "lib-2": []})

        (derivative,) = service.list_for_library(library_id="lib-1")

        assert sorted(store.namespace for store in derivative.graph_stores) == ["ns_a", "ns_b"]
        assert derivative.conflicts == []

    def test_withheld_set_keeps_its_vector_stores_and_acl_state(self) -> None:
        card = card_with_graphs(*_TWO_TARGETS)
        card.flows[0].details.jobs[0].runs[0].operators.append(
            DataCardOperator(type="vectordb", derivative_store=DataCardDerivativeStore(name="opensearch", path="docs"))
        )
        service = _graph_service(card=card, libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]})

        (derivative,) = service.list_for_library(library_id="lib-1")

        assert [store.path for store in derivative.vector_stores] == ["docs"]
        assert derivative.acl_state is AclState.UNPROTECTED
