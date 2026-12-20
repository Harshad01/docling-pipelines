# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for graph target admission."""

import logging
from dataclasses import replace
from datetime import datetime

import pytest

from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import (
    DerivativeConflict,
    DocumentSetDerivative,
    GraphResolutionEmbeddingSpec,
    GraphResolutionSpec,
    GraphStoreDerivative,
)
from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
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
from docpipe.core.retrieval.domain.embedding_allowlist import EmbeddingAllowlist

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
    embedding: GraphResolutionEmbeddingSpec | None = None,
) -> GraphStoreDerivative:
    return GraphStoreDerivative(
        backend=backend,
        connection=connection,
        namespace=namespace,
        resolution=GraphResolutionSpec(strategy="contextual", merge_above=0.88, embedding=embedding),
        retrievable=retrievable,
    )


def derivative(*stores: GraphStoreDerivative, set_id: str = "set-1") -> DocumentSetDerivative:
    return DocumentSetDerivative(document_set_id=set_id, graph_stores=list(stores))


def admit(
    *derivatives: DocumentSetDerivative,
    graph_stores=SERVER_CONNECTIONS,
    allowlist: EmbeddingAllowlist | None = None,
):
    return GraphTargetAdmission.admit(
        derivatives=list(derivatives),
        connections=GraphConnectionMap(graph_stores=graph_stores),
        allowlist=allowlist or EmbeddingAllowlist(),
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

    admission = GraphTargetAdmission.admit(
        derivatives=[derivative(graph_store(connection="finance"))], connections=spy, allowlist=EmbeddingAllowlist()
    )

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

        admission = GraphTargetAdmission.admit(
            derivatives=[resolved_from_card(retrievable=False)], connections=spy, allowlist=EmbeddingAllowlist()
        )

        assert admission.targets == ()
        assert admission.reasons == ("unavailable",)
        assert spy.resolved == []

    @pytest.mark.parametrize("recorded", [None, True], ids=["null", "true"])
    def test_null_and_true_go_through_the_normal_admission(self, recorded):
        admission = admit(resolved_from_card(retrievable=recorded))

        (target,) = admission.targets
        assert target.namespace == "kb"
        assert not admission.incomplete


class TestEmbeddingAllowlist:
    """A graph store with an embedding record is admitted only when the allowlist covers its model."""

    ALLOWLIST = EmbeddingAllowlist(
        allowed_models={"watsonx": frozenset({"ibm/slate-125m"}), "litellm": frozenset({"*"})},
        default_provider="litellm",
    )

    @staticmethod
    def embedding_store(*, provider: str | None, model_id: str | None) -> GraphStoreDerivative:
        return graph_store(embedding=GraphResolutionEmbeddingSpec(provider=provider, model_id=model_id))

    @pytest.mark.parametrize(
        ("provider", "model_id"),
        [
            ("watsonx", "ibm/slate-125m"),
            ("litellm", "any/model"),
            (None, "any/model"),
        ],
        ids=["exact_entry", "wildcard_entry", "null_provider_uses_default_provider"],
    )
    def test_an_allowed_model_is_admitted(self, provider, model_id):
        admission = admit(
            derivative(self.embedding_store(provider=provider, model_id=model_id)), allowlist=self.ALLOWLIST
        )

        assert len(admission.targets) == 1
        assert not admission.incomplete
        assert admission.notes == ()

    @pytest.mark.parametrize(
        ("provider", "model_id"),
        [
            ("watsonx", "ibm/other-model"),
            ("huggingface", "org/private-model"),
            ("litellm", None),
            ("watsonx", None),
            ("", "any/model"),
        ],
        ids=[
            "model_not_listed",
            "provider_without_entry",
            "null_model_id_with_wildcard",
            "null_model_id_exact_provider",
            "empty_provider_is_not_null",
        ],
    )
    def test_a_rejected_model_withholds_the_target_with_a_note(self, provider, model_id):
        spy = SpyConnectionMap(graph_stores=SERVER_CONNECTIONS)

        admission = GraphTargetAdmission.admit(
            derivatives=[derivative(self.embedding_store(provider=provider, model_id=model_id))],
            connections=spy,
            allowlist=self.ALLOWLIST,
        )

        assert admission.targets == ()
        assert admission.reasons == ("unavailable",)
        assert admission.notes == ("embedding_model_not_allowed",)
        assert spy.resolved == []

    def test_a_null_provider_is_rejected_when_no_default_provider_is_configured(self):
        allowlist = EmbeddingAllowlist(allowed_models={"litellm": frozenset({"*"})})

        admission = admit(derivative(self.embedding_store(provider=None, model_id="any/model")), allowlist=allowlist)

        assert admission.targets == ()
        assert admission.notes == ("embedding_model_not_allowed",)

    def test_a_missing_allowlist_rejects_every_embedding_record(self):
        admission = admit(derivative(self.embedding_store(provider="litellm", model_id="any/model")))

        assert admission.targets == ()
        assert admission.notes == ("embedding_model_not_allowed",)

    def test_a_lexical_only_target_is_admitted_with_an_empty_allowlist(self):
        admission = admit(derivative(graph_store(embedding=None)), allowlist=EmbeddingAllowlist())

        assert len(admission.targets) == 1
        assert not admission.incomplete
        assert admission.notes == ()

    def test_a_rejected_target_does_not_hide_other_targets(self):
        rejected = self.embedding_store(provider="huggingface", model_id="org/private-model")
        lexical = graph_store(connection="lib-a", namespace="other")

        admission = admit(derivative(rejected, lexical), allowlist=self.ALLOWLIST)

        assert [t.namespace for t in admission.targets] == ["other"]
        assert admission.reasons == ("unavailable",)
        assert admission.notes == ("embedding_model_not_allowed",)

    def test_a_rejection_exposes_no_model_name_provider_or_credential(self, caplog):
        store = self.embedding_store(provider="huggingface", model_id="org/private-model")

        with caplog.at_level(logging.DEBUG, logger="docpipe"):
            admission = admit(derivative(store), allowlist=self.ALLOWLIST)

        exposed = repr(admission) + caplog.text
        assert "org/private-model" not in exposed
        assert "huggingface" not in exposed
        assert "bolt://" not in exposed


class FakeDataCardSource(DataCardSourcePort):
    """Cards and library membership held in memory, so the real library listing runs."""

    def __init__(self, *, cards: dict[str, DataCard], libraries: dict[str, list[str]]) -> None:
        self._cards = cards
        self._libraries = libraries

    def get_card(self, *, document_set_id: str) -> DataCard | None:
        return self._cards[document_set_id]

    def get_updated_at(self, *, document_set_id: str) -> datetime | None:
        return None

    def list_document_set_ids(self, *, library_id: str) -> list[str]:
        return list(self._libraries[library_id])

    def is_shared_document_set(self, *, document_set_id: str) -> bool:
        return sum(document_set_id in members for members in self._libraries.values()) >= 2


def card_with_graph_stores(*targets: tuple[str, str]) -> DataCard:
    """Card whose latest run writes one neo4j store per ``(connection, namespace)`` target."""
    operators = [
        DataCardOperator(
            type="graph_store",
            node_id=f"graph-{index}",
            derivative_store=DataCardDerivativeStore(
                name="neo4j",
                path=namespace,
                connection=connection,
                resolution=DataCardGraphResolution(merge_above=0.88),
                retrievable=True,
            ),
        )
        for index, (connection, namespace) in enumerate(targets)
    ]
    run = DataCardRun(id="r1", executed_at="2026-01-01T00:00:00Z", operators=operators)
    return DataCard(
        propagate_source_acls=False,
        flows=[
            DataCardFlow(
                type="docpipe_flow", details=DataCardFlowDetails(id="f1", jobs=[DataCardJob(id="j1", runs=[run])])
            )
        ],
    )


def admit_library(*, cards: dict[str, DataCard], libraries: dict[str, list[str]], library_id: str):
    """List the library with the real resolver service, then admit its graph targets."""
    service = DerivativeQueryService(source=FakeDataCardSource(cards=cards, libraries=libraries))
    return GraphTargetAdmission.admit(
        derivatives=service.list_for_library(library_id=library_id),
        connections=GraphConnectionMap(graph_stores=SERVER_CONNECTIONS),
        allowlist=EmbeddingAllowlist(),
    )


class TestAmbiguousLibraryTarget:
    """A shared set whose graph target cannot be attributed to one library is withheld by the resolver."""

    TWO_TARGETS = (("lib-a", "ns-a"), ("lib-b", "ns-b"))

    def test_a_shared_set_with_two_targets_is_unavailable_and_issues_no_target(self):
        admission = admit_library(
            cards={"set-s": card_with_graph_stores(*self.TWO_TARGETS)},
            libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]},
            library_id="lib-1",
        )

        assert admission.targets == ()
        assert admission.reasons == ("unavailable",)
        assert admission.notes == ()

    def test_other_targets_of_the_library_continue(self):
        admission = admit_library(
            cards={
                "set-s": card_with_graph_stores(*self.TWO_TARGETS),
                "set-own": card_with_graph_stores(("lib-a", "own-ns")),
            },
            libraries={"lib-1": ["set-s", "set-own"], "lib-2": ["set-s"]},
            library_id="lib-1",
        )

        assert [(t.namespace, t.member_set_ids) for t in admission.targets] == [("own-ns", ("set-own",))]
        assert admission.reasons == ("unavailable",)

    def test_the_withheld_targets_are_not_named_in_the_outcome(self):
        admission = admit_library(
            cards={"set-s": card_with_graph_stores(*self.TWO_TARGETS)},
            libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]},
            library_id="lib-1",
        )

        assert "ns-a" not in repr(admission)
        assert "ns-b" not in repr(admission)

    def test_a_shared_set_with_one_target_is_admitted_normally(self):
        admission = admit_library(
            cards={"set-s": card_with_graph_stores(self.TWO_TARGETS[0])},
            libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]},
            library_id="lib-1",
        )

        (target,) = admission.targets
        assert (target.namespace, target.member_set_ids) == ("ns-a", ("set-s",))
        assert not admission.incomplete

    def test_a_shared_set_holding_both_default_spellings_is_one_target(self):
        admission = admit_library(
            cards={"set-s": card_with_graph_stores((None, "kb"), ("default", "kb"))},
            libraries={"lib-1": ["set-s"], "lib-2": ["set-s"]},
            library_id="lib-1",
        )

        (target,) = admission.targets
        assert (target.connection.name, target.namespace, target.member_set_ids) == ("default", "kb", ("set-s",))
        assert not admission.incomplete

    def test_a_non_shared_set_with_two_targets_is_admitted_normally(self):
        admission = admit_library(
            cards={"set-s": card_with_graph_stores(*self.TWO_TARGETS)},
            libraries={"lib-1": ["set-s"], "lib-2": []},
            library_id="lib-1",
        )

        assert sorted(t.namespace for t in admission.targets) == ["ns-a", "ns-b"]
        assert not admission.incomplete

    def test_the_conflict_alone_withholds_the_set_even_if_stores_were_attached(self):
        ambiguous = replace(
            derivative(graph_store(connection="lib-a"), set_id="set-s"),
            conflicts=[DerivativeConflict(provider="neo4j", kind="ambiguous_library_target")],
        )

        admission = admit(ambiguous)

        assert admission.targets == ()
        assert admission.reasons == ("unavailable",)
