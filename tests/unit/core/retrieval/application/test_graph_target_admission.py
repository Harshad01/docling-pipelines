# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for graph target admission."""

from dataclasses import replace

import pytest

from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import (
    DocumentSetDerivative,
    GraphResolutionSpec,
    GraphStoreDerivative,
)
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
from docpipe.core.retrieval.application.graph_connections import GraphConnection, GraphConnectionMap
from docpipe.core.retrieval.application.graph_target_admission import GraphTargetAdmission

SERVER_CONNECTIONS = {
    "neo4j": {
        "default": {"uri": "bolt://default-db:7687", "database": "neo4j"},
        "lib-a": {"uri": "bolt://db-a:7687", "database": "alpha"},
        "lib-b": {"uri": "bolt://db-b:7687", "database": "beta"},
    },
    "file": {"default": {"storage_path": "/srv/graphs/kb.duckdb"}},
}


def graph_store(
    *,
    backend: str = "neo4j",
    connection: str | None = None,
    namespace: str = "kb",
    retrievable: bool = True,
) -> GraphStoreDerivative:
    return GraphStoreDerivative(
        backend=backend,
        connection=connection,
        namespace=namespace,
        resolution=GraphResolutionSpec(strategy="contextual", merge_above=0.88),
        retrievable=retrievable,
    )


def derivative(*stores: GraphStoreDerivative, set_id: str = "set-1") -> DocumentSetDerivative:
    return DocumentSetDerivative(document_set_id=set_id, graph_stores=list(stores))


def admit(*derivatives: DocumentSetDerivative, graph_stores=SERVER_CONNECTIONS):
    return GraphTargetAdmission.admit(
        derivatives=list(derivatives), connections=GraphConnectionMap(graph_stores=graph_stores)
    )


def resolved_from_card(*, retrievable: bool | None, set_id: str = "set-1") -> DocumentSetDerivative:
    """Resolve a card with the real resolver, as the library listing does."""
    store = DataCardDerivativeStore(
        name="neo4j",
        path="kb",
        resolution=DataCardGraphResolution(merge_above=0.88),
        retrievable=retrievable,
    )
    run = DataCardRun(
        id="r1",
        executed_at="2026-01-01T00:00:00Z",
        operators=[DataCardOperator(type="graph_store", node_id="graph", derivative_store=store)],
    )
    card = DataCard(
        propagate_source_acls=False,
        flows=[
            DataCardFlow(
                type="docpipe_flow", details=DataCardFlowDetails(id="f1", jobs=[DataCardJob(id="j1", runs=[run])])
            )
        ],
    )
    return replace(DerivativeResolution.resolve(card=card), document_set_id=set_id)


class SpyConnectionMap(GraphConnectionMap):
    def __init__(self, *, graph_stores) -> None:
        super().__init__(graph_stores=graph_stores)
        self.resolved: list[tuple[str, str | None]] = []

    def resolve(self, *, backend: str, connection: str | None) -> GraphConnection | None:
        self.resolved.append((backend, connection))
        return super().resolve(backend=backend, connection=connection)


@pytest.mark.parametrize("connection", [None, "default"], ids=["omitted_or_null", "explicit_default"])
def test_omitted_null_and_explicit_default_connection_admit_the_default_entry(connection):
    admission = admit(derivative(graph_store(connection=connection)))

    (target,) = admission.targets
    assert target.connection.name == "default"
    assert target.connection.settings == SERVER_CONNECTIONS["neo4j"]["default"]
    assert not admission.incomplete


def test_two_libraries_with_different_connection_names_each_get_their_own_database():
    first = admit(derivative(graph_store(connection="lib-a")))
    second = admit(derivative(graph_store(connection="lib-b")))

    (first_target,) = first.targets
    (second_target,) = second.targets
    assert first_target.connection.settings["database"] == "alpha"
    assert second_target.connection.settings["database"] == "beta"


def test_same_backend_and_namespace_with_different_connection_names_stay_separate_targets():
    admission = admit(
        derivative(graph_store(connection="lib-a"), set_id="set-a"),
        derivative(graph_store(connection="lib-b"), set_id="set-b"),
    )

    assert [(t.connection.name, t.member_set_ids) for t in admission.targets] == [
        ("lib-a", ("set-a",)),
        ("lib-b", ("set-b",)),
    ]


def test_sets_sharing_backend_connection_and_namespace_become_one_target():
    admission = admit(
        derivative(graph_store(connection=None), set_id="set-a"),
        derivative(graph_store(connection="default"), set_id="set-b"),
    )

    (target,) = admission.targets
    assert target.member_set_ids == ("set-a", "set-b")


def test_an_unmapped_label_is_unavailable_and_never_reaches_default():
    spy = SpyConnectionMap(graph_stores=SERVER_CONNECTIONS)

    admission = GraphTargetAdmission.admit(derivatives=[derivative(graph_store(connection="finance"))], connections=spy)

    assert admission.targets == ()
    assert admission.reasons == ("unavailable",)
    assert spy.resolved == [("neo4j", "finance")]


def test_an_unmapped_target_does_not_hide_a_mapped_one():
    admission = admit(
        derivative(graph_store(connection="finance", namespace="a"), graph_store(connection="lib-a", namespace="b"))
    )

    (target,) = admission.targets
    assert (target.connection.name, target.namespace) == ("lib-a", "b")
    assert admission.reasons == ("unavailable",)


def test_a_failed_credential_resolution_is_unavailable_and_exposes_nothing(monkeypatch):
    monkeypatch.delenv("GRAPH_TEST_UNSET_PASSWORD", raising=False)
    monkeypatch.setenv("GRAPH_TEST_NEO4J_USER", "graph-admin")
    server = {
        "neo4j": {
            "default": {"user": "${GRAPH_TEST_NEO4J_USER}", "password": "${GRAPH_TEST_UNSET_PASSWORD}"},
            "lib-a": SERVER_CONNECTIONS["neo4j"]["lib-a"],
        }
    }

    admission = admit(derivative(graph_store(connection=None), graph_store(connection="lib-a")), graph_stores=server)

    assert [t.connection.name for t in admission.targets] == ["lib-a"]
    assert admission.reasons == ("unavailable",)
    assert "graph-admin" not in repr(admission)


def test_a_file_target_takes_its_storage_path_from_server_configuration():
    admission = admit(derivative(graph_store(backend="file")))

    (target,) = admission.targets
    assert target.backend == "file"
    assert target.connection.settings["storage_path"] == "/srv/graphs/kb.duckdb"


def test_the_admission_repr_hides_connection_settings():
    admission = admit(derivative(graph_store(connection="lib-a")))

    assert "bolt://db-a:7687" not in repr(admission)


def test_every_target_unavailable_leaves_no_targets():
    admission = admit(derivative(graph_store(connection="finance")), graph_stores={})

    assert admission.targets == ()
    assert admission.incomplete


def test_a_library_without_graph_stores_is_complete_and_empty():
    admission = admit(derivative())

    assert admission.targets == ()
    assert not admission.incomplete


def test_a_derivative_without_a_document_set_id_is_rejected():
    with pytest.raises(ValueError, match="document set ID"):
        admit(DocumentSetDerivative(graph_stores=[graph_store()]))


class TestPersistedRetrievableFlag:
    """The flag comes from the real resolver, which keeps an explicit false from the card."""

    def test_explicit_false_is_skipped_without_resolving_a_connection(self):
        spy = SpyConnectionMap(graph_stores=SERVER_CONNECTIONS)

        admission = GraphTargetAdmission.admit(derivatives=[resolved_from_card(retrievable=False)], connections=spy)

        assert admission.targets == ()
        assert admission.reasons == ("unavailable",)
        assert spy.resolved == []

    @pytest.mark.parametrize("recorded", [None, True], ids=["null", "true"])
    def test_null_and_true_go_through_the_normal_admission(self, recorded):
        admission = admit(resolved_from_card(retrievable=recorded))

        (target,) = admission.targets
        assert target.namespace == "kb"
        assert not admission.incomplete
