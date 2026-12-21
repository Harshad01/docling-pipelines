# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Initialization of graph handles: which targets get one, and what a handle is bound to."""

from __future__ import annotations

import logging
from dataclasses import replace

import duckdb
import pytest

from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import AclState, DerivativeConflict
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, ReadEnvelope
from docpipe.core.retrieval.application.graph_target_initializer import GraphTargetInitializer
from tests.unit.core.assets.derivatives.data_card_fixtures import card_with_graphs
from tests.unit.core.retrieval.application.fakes import CALLER, FakeDocument, FakeSourceStore
from tests.unit.core.retrieval.application.graph_run_fakes import (
    LIBRARY,
    FakeGraphReader,
    FakeOpener,
    FixedResolver,
    derivative,
    graph_store,
    make_resolver,
)


def _store() -> FakeSourceStore:
    store = FakeSourceStore()
    store.add(set_id="set-open", document_id="doc-a", document=FakeDocument("h1"))
    store.add(set_id="set-prot", document_id="doc-b", document=FakeDocument("h2", users=(CALLER,)))
    store.add(set_id="set-other", document_id="doc-c", document=FakeDocument("h3"))
    return store


def _initialize(
    *derivatives, opener: FakeOpener | None = None, store: FakeSourceStore | None = None, graph_stores=None
):
    resolver = FixedResolver(*derivatives)
    initializer = GraphTargetInitializer(
        resolver=make_resolver(resolver=resolver, store=store or _store(), graph_stores=graph_stores),
        open_reader=opener or FakeOpener(),
    )
    return initializer.initialize(library_id=LIBRARY, caller=CALLER, deadline=CallDeadline.start())


class TestHandlesForPopulatedTargets:
    def test_a_populated_target_gets_a_handle_bound_to_backend_connection_namespace_and_sets(self):
        initialization = _initialize(derivative("set-open", graph_store()), derivative("set-other", graph_store()))

        (graph_id,) = initialization.handles.graph_ids()
        binding = initialization.handles.binding(graph_id=graph_id)
        assert binding is not None
        assert (binding.key.backend, binding.key.connection, binding.key.namespace) == ("neo4j", "default", "kb")
        assert binding.member_set_ids == ("set-open", "set-other")
        assert not initialization.incomplete

    def test_two_connections_with_the_same_backend_and_namespace_get_distinct_handles_and_readers(self):
        opener = FakeOpener()
        opener.per_target[("default", "kb")] = FakeGraphReader()
        opener.per_target[("lib-b", "kb")] = FakeGraphReader()

        initialization = _initialize(
            derivative("set-open", graph_store(connection=None)),
            derivative("set-other", graph_store(connection="lib-b")),
            opener=opener,
        )

        first, second = initialization.handles.graph_ids()
        assert first != second
        assert initialization.handles.binding(graph_id=first).reader is opener.per_target[("default", "kb")]
        assert initialization.handles.binding(graph_id=second).reader is opener.per_target[("lib-b", "kb")]

    def test_the_probe_reads_only_the_scope_of_the_caller(self):
        opener = FakeOpener()

        _initialize(derivative("set-prot", graph_store(), acl=AclState.PROTECTED), opener=opener)

        (probe,) = opener.reader.reads(method="has_authorized_completed_document")
        assert dict(probe["scope"].grants[0].documents) == {"doc-b": "content:h2"}
        assert probe["scope"].caller == CALLER

    def test_a_handle_does_not_reveal_the_target(self):
        initialization = _initialize(derivative("set-open", graph_store()))

        (graph_id,) = initialization.handles.graph_ids()
        for private in ("neo4j", "kb", "default", "set-open", "private-host"):
            assert private not in graph_id

    def test_each_run_issues_its_own_handles(self):
        first = _initialize(derivative("set-open", graph_store()))
        second = _initialize(derivative("set-open", graph_store()))

        (first_id,) = first.handles.graph_ids()
        (second_id,) = second.handles.graph_ids()
        assert first_id != second_id
        assert second.handles.binding(graph_id=first_id) is None


class TestTargetsWithoutHandles:
    def test_an_unmapped_connection_label_gets_no_handle_and_is_never_sent_to_default(self):
        opener = FakeOpener()

        initialization = _initialize(derivative("set-open", graph_store(connection="finance")), opener=opener)

        assert initialization.handles.graph_ids() == ()
        assert initialization.reasons == ("unavailable",)
        assert opener.opened == []

    def test_a_failed_credential_reference_gets_no_handle(self, monkeypatch):
        monkeypatch.delenv("GRAPH_RUN_UNSET_PASSWORD", raising=False)
        server = {"neo4j": {"default": {"uri": "bolt://h:7687", "password": "${GRAPH_RUN_UNSET_PASSWORD}"}}}
        opener = FakeOpener()

        initialization = _initialize(derivative("set-open", graph_store()), opener=opener, graph_stores=server)

        assert initialization.handles.graph_ids() == ()
        assert initialization.reasons == ("unavailable",)
        assert opener.opened == []

    def test_an_unreachable_store_gets_no_handle(self):
        opener = FakeOpener(error=ConnectionError("bolt://private-host:7687 refused"))

        initialization = _initialize(derivative("set-open", graph_store()), opener=opener)

        assert initialization.handles.graph_ids() == ()
        assert initialization.reasons == ("unavailable",)

    def test_a_duckdb_connection_exception_on_open_is_unavailable_not_a_crash(self):
        opener = FakeOpener(error=duckdb.ConnectionException("cannot open the file"))

        initialization = _initialize(derivative("set-open", graph_store(backend="file")), opener=opener)

        assert initialization.handles.graph_ids() == ()
        assert initialization.reasons == ("unavailable",)

    @pytest.mark.parametrize(
        "probe",
        [
            ReadEnvelope(items=(False,), incomplete=False),
            ReadEnvelope(items=(False,), incomplete=True, reasons=("unavailable",)),
            ReadEnvelope(items=(), incomplete=True, reasons=("deadline",)),
        ],
        ids=["file_empty_or_foreign_only", "neo4j_empty_or_foreign_only", "probe_stopped"],
    )
    def test_an_empty_or_foreign_only_namespace_gets_no_handle_and_the_reader_is_closed(self, probe):
        reader = FakeGraphReader(probe=probe)

        initialization = _initialize(derivative("set-open", graph_store()), opener=FakeOpener(reader=reader))

        assert initialization.handles.graph_ids() == ()
        assert initialization.reasons == ("unavailable",)
        assert reader.closed

    def test_a_probe_that_raises_gets_no_handle_and_the_reader_is_closed(self):
        reader = FakeGraphReader()
        reader.errors["has_authorized_completed_document"] = RuntimeError("driver detail")

        initialization = _initialize(derivative("set-open", graph_store()), opener=FakeOpener(reader=reader))

        assert initialization.handles.graph_ids() == ()
        assert reader.closed

    def test_a_target_whose_sets_all_have_unknown_acl_gets_no_handle_and_no_reader(self):
        opener = FakeOpener()

        initialization = _initialize(derivative("set-open", graph_store(), acl=AclState.UNKNOWN), opener=opener)

        assert initialization.handles.graph_ids() == ()
        assert opener.opened == []
        assert initialization.reasons == ("unavailable",)

    def test_a_target_failure_does_not_hide_a_populated_target(self):
        initialization = _initialize(
            derivative("set-open", graph_store(connection="finance", namespace="lost")),
            derivative("set-other", graph_store()),
        )

        assert len(initialization.handles.graph_ids()) == 1
        assert initialization.reasons == ("unavailable",)

    def test_no_graph_derivative_is_complete_and_empty(self):
        initialization = _initialize(derivative("set-open"))

        assert initialization.handles.graph_ids() == ()
        assert not initialization.incomplete

    def test_the_ambiguous_shared_target_is_withheld_without_a_probe(self):
        opener = FakeOpener()
        shared = replace(
            derivative("set-open", graph_store()),
            conflicts=[DerivativeConflict(provider="neo4j", kind="ambiguous_library_target")],
        )

        initialization = _initialize(shared, opener=opener)

        assert initialization.handles.graph_ids() == ()
        assert opener.opened == []
        assert initialization.reasons == ("unavailable",)


class TestPersistedRetrievableFlag:
    """The flag comes from the real resolver: an explicit false is skipped without a probe, a null is probed."""

    @staticmethod
    def _resolved(*, retrievable: bool | None):
        card = card_with_graphs(("neo4j", None, "kb"), retrievable=retrievable)
        return replace(DerivativeResolution.resolve(card=card), document_set_id="set-open")

    def test_an_explicit_false_is_skipped_without_opening_a_reader(self):
        opener = FakeOpener()

        initialization = _initialize(self._resolved(retrievable=False), opener=opener)

        assert initialization.handles.graph_ids() == ()
        assert opener.opened == []
        assert initialization.reasons == ("unavailable",)

    @pytest.mark.parametrize("recorded", [None, True], ids=["null", "true"])
    def test_a_null_or_true_value_is_probed_and_gets_a_handle(self, recorded):
        opener = FakeOpener()

        initialization = _initialize(self._resolved(retrievable=recorded), opener=opener)

        assert len(initialization.handles.graph_ids()) == 1
        assert len(opener.reader.reads(method="has_authorized_completed_document")) == 1


class TestLogging:
    def test_failures_log_only_the_exception_type(self, caplog):
        opener = FakeOpener(error=ConnectionError("bolt://private-host:7687 refused for svc"))

        with caplog.at_level(logging.DEBUG, logger="docpipe"):
            _initialize(derivative("set-open", graph_store()), opener=opener)

        text = caplog.text
        assert "private-host" not in text
        assert "7687" not in text
        assert "svc" not in text
