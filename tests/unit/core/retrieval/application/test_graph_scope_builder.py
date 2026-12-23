# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for graph scope construction from resolved library derivatives."""

from __future__ import annotations

import time
from collections.abc import Mapping

import pytest

from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    DocumentSetDerivative,
    GraphResolutionSpec,
    GraphStoreDerivative,
)
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.operators.graph.domain.projection import ACL_PROTECTED, ACL_UNKNOWN, ACL_UNPROTECTED
from docpipe.core.operators.graph.domain.read_contract import (
    MAX_LIBRARY_DOCUMENTS,
    MAX_LIBRARY_SETS,
    CallDeadline,
)
from docpipe.core.retrieval.application.graph_scope_builder import GraphScopeBuilder
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from tests.unit.core.retrieval.application.fakes import (
    CALLER,
    LOCAL_PRINCIPAL,
    NAMESPACE,
    FakeDocument,
    FakeSourceStore,
    expire_now,
)

LIBRARY = "library-1"


class _Resolver(DerivativeResolverPort):
    def __init__(
        self, *, derivatives: list[DocumentSetDerivative], error: Exception | None = None, delay: float = 0.0
    ) -> None:
        self._derivatives = derivatives
        self._error = error
        self._delay = delay
        self.calls = 0

    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        raise NotImplementedError

    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        self.calls += 1
        time.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return self._derivatives


def _graph(
    *, namespace: str = NAMESPACE, connection: str | None = None, retrievable: bool = True, backend: str = "neo4j"
) -> GraphStoreDerivative:
    return GraphStoreDerivative(
        backend=backend,
        namespace=namespace,
        resolution=GraphResolutionSpec(strategy="lexical", merge_above=0.9),
        connection=connection,
        retrievable=retrievable,
    )


def _derivative(
    set_id: str, *, acl: AclState = AclState.UNPROTECTED, stores: list[GraphStoreDerivative] | None = None
) -> DocumentSetDerivative:
    return DocumentSetDerivative(
        document_set_id=set_id, acl_state=acl, graph_stores=[_graph()] if stores is None else stores
    )


def _builder(*, resolver: DerivativeResolverPort, membership: FakeSourceStore) -> GraphScopeBuilder:
    return GraphScopeBuilder(resolver=resolver, membership=membership, reserved_principals=frozenset({LOCAL_PRINCIPAL}))


def _build(store: FakeSourceStore, *derivatives: DocumentSetDerivative, deadline: CallDeadline | None = None):
    builder = _builder(resolver=_Resolver(derivatives=list(derivatives)), membership=store)
    return builder.build(library_id=LIBRARY, caller=CALLER, deadline=deadline or CallDeadline.start())


def _store(**sets: Mapping[str, str | None]) -> FakeSourceStore:
    store = FakeSourceStore()
    for set_id, documents in sets.items():
        for document_id, doc_hash in documents.items():
            store.add(set_id=set_id, document_id=document_id, document=FakeDocument(doc_hash))
    return store


def _only_scope(envelope):
    assert len(envelope.items) == 1
    return envelope.items[0].scope


class TestScopeContents:
    def test_each_set_keeps_its_own_acl_state_and_content_revisions_from_the_raw_hash(self) -> None:
        store = _store(open={"a": "h1"})
        for document_id, doc_hash in {"b": "h2", "c": "h3"}.items():
            store.add(set_id="prot", document_id=document_id, document=FakeDocument(doc_hash, users=(CALLER,)))

        envelope = _build(store, _derivative("open"), _derivative("prot", acl=AclState.PROTECTED))

        scope = _only_scope(envelope)
        assert not envelope.incomplete
        assert [(grant.set_id, grant.acl_state, dict(grant.documents)) for grant in scope.grants] == [
            ("open", ACL_UNPROTECTED, {"a": "content:h1"}),
            ("prot", ACL_PROTECTED, {"b": "content:h2", "c": "content:h3"}),
        ]
        assert (scope.library_id, scope.caller, scope.namespace) == (LIBRARY, CALLER, NAMESPACE)

    def test_unknown_set_contributes_an_empty_grant_and_its_attachment_is_never_read(self) -> None:
        store = _store(open={"a": "h1"}, unk={"b": "h2"})

        scope = _only_scope(_build(store, _derivative("open"), _derivative("unk", acl=AclState.UNKNOWN)))

        assert [(grant.set_id, grant.acl_state, dict(grant.documents)) for grant in scope.grants] == [
            ("open", ACL_UNPROTECTED, {"a": "content:h1"}),
            ("unk", ACL_UNKNOWN, {}),
        ]
        assert store.inventory_calls == ["open"]
        assert store.count_calls == ["unk"]

    def test_missing_revision_stays_in_the_allowlist_but_is_not_a_candidate(self) -> None:
        store = _store(open={"a": None, "b": "h2"})

        scope = _only_scope(_build(store, _derivative("open")))

        assert dict(scope.grants[0].documents) == {"a": None, "b": "content:h2"}
        assert scope.membership_candidates(document_id="a") == ()
        assert len(scope.membership_candidates(document_id="b")) == 1

    def test_member_document_missing_from_the_graph_keeps_the_scope_complete(self) -> None:
        # The graph holds no rows for "ghost"; membership alone decides the allowlist, so nothing else changes.
        store = _store(open={"a": "h1", "ghost": "h9"})

        envelope = _build(store, _derivative("open"))

        assert not envelope.incomplete
        assert set(_only_scope(envelope).grants[0].documents) == {"a", "ghost"}

    def test_sets_outside_the_library_and_foreign_documents_are_never_listed(self) -> None:
        store = _store(open={"a": "h1"}, other={"foreign": "h7"})

        scope = _only_scope(_build(store, _derivative("open")))

        assert store.inventory_calls == ["open"]
        assert "foreign" not in scope.grants_by_document()


class TestTargets:
    def test_only_sets_with_the_same_graph_target_contribute_to_it(self) -> None:
        store = _store(a={"d1": "h1"}, b={"d2": "h2"})
        other = _graph(namespace="other-ns")

        envelope = _build(store, _derivative("a"), _derivative("b", stores=[other]))

        by_namespace = {item.scope.namespace: item.scope for item in envelope.items}
        assert [grant.set_id for grant in by_namespace[NAMESPACE].grants] == ["a"]
        assert [grant.set_id for grant in by_namespace["other-ns"].grants] == ["b"]

    def test_omitted_null_and_default_connection_are_one_target_and_other_labels_are_separate(self) -> None:
        store = _store(a={"d1": "h1"}, b={"d2": "h2"}, c={"d3": "h3"}, d={"d4": "h4"})
        derivatives = [
            _derivative("a", stores=[_graph(connection=None)]),
            _derivative("b", stores=[_graph(connection="default")]),
            _derivative("c", stores=[_graph(connection="warehouse")]),
            _derivative("d", stores=[_graph(connection="warehouse", backend="file")]),
        ]

        envelope = _build(store, *derivatives)

        targets = {(item.backend, item.connection): [g.set_id for g in item.scope.grants] for item in envelope.items}
        assert targets == {
            ("neo4j", "default"): ["a", "b"],
            ("neo4j", "warehouse"): ["c"],
            ("file", "warehouse"): ["d"],
        }

    def test_an_empty_connection_label_is_not_folded_into_default(self) -> None:
        store = _store(a={"d1": "h1"}, b={"d2": "h2"})
        derivatives = [_derivative("a", stores=[_graph(connection="")]), _derivative("b", stores=[_graph()])]

        envelope = _build(store, *derivatives)

        targets = {item.connection: [g.set_id for g in item.scope.grants] for item in envelope.items}
        assert targets == {"": ["a"], "default": ["b"]}

    def test_non_retrievable_graph_is_skipped_and_never_listed(self) -> None:
        store = _store(a={"d1": "h1"})

        envelope = _build(store, _derivative("a", stores=[_graph(retrievable=False)]))

        assert envelope.items == ()
        assert not envelope.incomplete
        assert store.inventory_calls == []

    def test_library_without_graph_stores_is_complete_and_empty(self) -> None:
        envelope = _build(_store(a={"d1": "h1"}), _derivative("a", stores=[]))

        assert envelope.items == ()
        assert not envelope.incomplete

    def test_a_set_in_two_targets_is_listed_once(self) -> None:
        store = _store(a={"d1": "h1"})
        stores = [_graph(), _graph(namespace="other-ns")]

        envelope = _build(store, _derivative("a", stores=stores))

        assert len(envelope.items) == 2
        assert store.inventory_calls == ["a"]

    def test_a_target_listed_twice_by_one_set_yields_one_grant(self) -> None:
        store = _store(a={"d1": "h1"})

        scope = _only_scope(_build(store, _derivative("a", stores=[_graph(), _graph(connection="default")])))

        assert [grant.set_id for grant in scope.grants] == ["a"]

    def test_derivative_without_a_set_id_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="document set id"):
            _build(_store(), DocumentSetDerivative(document_set_id=None, graph_stores=[_graph()]))


class TestIncompleteInventory:
    def test_unreadable_member_makes_the_whole_library_unavailable(self) -> None:
        store = _store(a={"d1": "h1"}, b={"d2": "h2"})
        store.broken_sets.add("b")

        envelope = _build(store, _derivative("a"), _derivative("b"))

        assert envelope.items == ()
        assert envelope.incomplete
        assert envelope.reasons == ("unavailable",)

    def test_an_unreadable_member_hides_the_targets_it_does_not_contribute_to_as_well(self) -> None:
        store = _store(a={"d1": "h1"}, b={"d2": "h2"})
        store.broken_sets.add("b")

        envelope = _build(store, _derivative("a"), _derivative("b", stores=[_graph(namespace="other-ns")]))

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    @pytest.mark.parametrize("acl", [AclState.UNPROTECTED, AclState.UNKNOWN])
    def test_an_uncountable_member_without_graph_makes_the_whole_library_unavailable(self, acl: AclState) -> None:
        store = _store(graph={"g0": "h"})
        derivatives = [_derivative("missing", acl=acl, stores=[]), _derivative("graph")]

        envelope = _build(store, *derivatives)

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    def test_an_uncountable_unknown_acl_member_of_the_same_graph_makes_the_library_unavailable(self) -> None:
        store = _store(graph={"g0": "h"})

        envelope = _build(store, _derivative("graph"), _derivative("missing", acl=AclState.UNKNOWN))

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    def test_a_set_whose_revisions_cannot_be_listed_only_withholds_its_own_targets(self) -> None:
        store = _store(a={"d1": "h1"}, b={"d2": "h2"})
        store.unlistable_sets.add("b")

        envelope = _build(store, _derivative("a"), _derivative("b", stores=[_graph(namespace="other-ns")]))

        assert [item.scope.namespace for item in envelope.items] == [NAMESPACE]
        assert envelope.incomplete
        assert envelope.reasons == ("unavailable",)
        assert store.count_calls == ["b"]

    def test_the_count_of_an_unlistable_set_is_charged_to_the_library_bound(self) -> None:
        sets = {"big": {f"b{m}": f"h{m}" for m in range(MAX_LIBRARY_DOCUMENTS)}, "graph": {"g0": "h"}}
        store = _store(**sets)
        store.unlistable_sets.add("big")

        envelope = _build(store, _derivative("big", stores=[_graph(namespace="other-ns")]), _derivative("graph"))

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    def test_set_without_an_attachment_is_unavailable(self) -> None:
        envelope = _build(FakeSourceStore(), _derivative("never-stored"))

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    def test_a_shared_unreadable_set_removes_every_target_it_contributes_to(self) -> None:
        store = _store(a={"d1": "h1"})
        store.broken_sets.add("a")
        stores = [_graph(), _graph(namespace="other-ns")]

        envelope = _build(store, _derivative("a", stores=stores))

        assert envelope.items == ()

    def test_resolver_failure_makes_graph_unavailable(self) -> None:
        resolver = _Resolver(derivatives=[], error=DocpipeException("no library", status_code=404))
        builder = _builder(resolver=resolver, membership=FakeSourceStore())

        envelope = builder.build(library_id=LIBRARY, caller=CALLER, deadline=CallDeadline.start())

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    def test_slow_resolution_that_uses_up_the_deadline_makes_graph_unavailable_without_reads(self) -> None:
        store = _store(a={"d1": "h1"})
        resolver = _Resolver(derivatives=[_derivative("a")], delay=0.05)
        builder = _builder(resolver=resolver, membership=store)

        envelope = builder.build(library_id=LIBRARY, caller=CALLER, deadline=CallDeadline.start(remaining_seconds=0.01))

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)
        assert store.inventory_calls == []


class TestLibrarySizeBound:
    def test_more_than_the_set_bound_is_unavailable_before_any_inventory(self) -> None:
        store = _store(**{f"s{n}": {"d": "h"} for n in range(MAX_LIBRARY_SETS + 1)})
        derivatives = [_derivative(f"s{n}") for n in range(MAX_LIBRARY_SETS + 1)]

        envelope = _build(store, *derivatives)

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)
        assert store.inventory_calls == []

    def test_exactly_the_set_and_document_bounds_are_available(self) -> None:
        per_set = MAX_LIBRARY_DOCUMENTS // MAX_LIBRARY_SETS
        sets = {f"s{n}": {f"d{n}-{m}": f"h{n}-{m}" for m in range(per_set)} for n in range(MAX_LIBRARY_SETS)}
        derivatives = [_derivative(f"s{n}") for n in range(MAX_LIBRARY_SETS)]

        envelope = _build(_store(**sets), *derivatives)

        assert not envelope.incomplete
        assert sum(len(grant.documents) for grant in _only_scope(envelope).grants) == MAX_LIBRARY_DOCUMENTS

    def test_one_document_over_the_bound_makes_every_target_unavailable(self) -> None:
        sets = {
            "a": {f"a{m}": f"h{m}" for m in range(MAX_LIBRARY_DOCUMENTS // 2)},
            "b": {f"b{m}": f"h{m}" for m in range(MAX_LIBRARY_DOCUMENTS // 2)},
            "c": {"c0": "h"},
        }
        derivatives = [_derivative("a"), _derivative("b"), _derivative("c", stores=[_graph(namespace="other-ns")])]

        envelope = _build(_store(**sets), *derivatives)

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    @pytest.mark.parametrize("big_acl", [AclState.UNPROTECTED, AclState.UNKNOWN])
    @pytest.mark.parametrize("big_stores", [[], [_graph(retrievable=False)]])
    def test_a_member_without_graph_contribution_still_counts_toward_the_bound(
        self, big_acl: AclState, big_stores: list[GraphStoreDerivative]
    ) -> None:
        sets = {"big": {f"b{m}": f"h{m}" for m in range(MAX_LIBRARY_DOCUMENTS)}, "graph": {"g0": "h"}}
        derivatives = [_derivative("big", acl=big_acl, stores=big_stores), _derivative("graph")]

        envelope = _build(_store(**sets), *derivatives)

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    def test_the_uncounted_member_after_the_graph_set_also_breaks_the_bound(self) -> None:
        sets = {"graph": {"g0": "h"}, "big": {f"b{m}": f"h{m}" for m in range(MAX_LIBRARY_DOCUMENTS)}}
        derivatives = [_derivative("graph"), _derivative("big", stores=[])]

        assert _build(_store(**sets), *derivatives).items == ()

    def test_exactly_the_bound_across_graph_and_non_graph_members_is_available(self) -> None:
        sets = {"big": {f"b{m}": f"h{m}" for m in range(MAX_LIBRARY_DOCUMENTS - 1)}, "graph": {"g0": "h"}}
        derivatives = [_derivative("big", stores=[]), _derivative("graph")]

        envelope = _build(_store(**sets), *derivatives)

        assert not envelope.incomplete
        assert set(_only_scope(envelope).grants[0].documents) == {"g0"}


class TestDeadlineBeforeReads:
    def test_expired_deadline_never_reaches_the_resolver(self) -> None:
        resolver = _Resolver(derivatives=[_derivative("a")])
        builder = _builder(resolver=resolver, membership=_store(a={"d1": "h1"}))

        envelope = builder.build(library_id=LIBRARY, caller=CALLER, deadline=CallDeadline.start(remaining_seconds=0))

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)
        assert resolver.calls == 0

    def test_deadline_that_expires_during_one_inventory_stops_the_next_one_from_starting(self) -> None:
        store = _store(a={"d1": "h1"}, b={"d2": "h2"})
        deadline = CallDeadline.start()
        store.on_read = lambda: expire_now(deadline=deadline)

        envelope = _build(store, _derivative("a"), _derivative("b"), deadline=deadline)

        assert store.inventory_calls == ["a"]
        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)


class TestDeadlineDuringReads:
    def test_deadline_that_expires_during_the_last_inventory_makes_every_target_unavailable(self) -> None:
        store = _store(a={"d1": "h1"}, b={"d2": "h2"})
        deadline = CallDeadline.start()
        store.on_read = lambda: expire_now(deadline=deadline) if store.inventory_calls[-1:] == ["b"] else None

        envelope = _build(store, _derivative("a"), _derivative("b"), deadline=deadline)

        assert store.inventory_calls == ["a", "b"]
        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)

    def test_deadline_that_expires_during_a_count_makes_every_target_unavailable(self) -> None:
        store = _store(a={"d1": "h1"}, none={"d2": "h2"})
        deadline = CallDeadline.start()
        store.on_read = lambda: expire_now(deadline=deadline) if store.count_calls else None

        envelope = _build(store, _derivative("a"), _derivative("none", stores=[]), deadline=deadline)

        assert envelope.items == ()
        assert envelope.reasons == ("unavailable",)


class TestCallerPrefilteredScope:
    @staticmethod
    def _protected_scope(**documents: FakeDocument):
        store = FakeSourceStore()
        for document_id, document in documents.items():
            store.add(set_id="prot", document_id=document_id, document=document)
        envelope = _build(store, _derivative("prot", acl=AclState.PROTECTED))
        return store, _only_scope(envelope)

    def test_protected_set_lists_only_documents_that_name_the_caller(self) -> None:
        _, scope = self._protected_scope(
            listed=FakeDocument("h1", users=(CALLER, "other")),
            other=FakeDocument("h2", users=("other",)),
            empty=FakeDocument("h3", users=()),
            unset=FakeDocument("h4", users=None),
        )

        assert dict(scope.grants[0].documents) == {"listed": "content:h1"}

    def test_reserved_principal_is_denied_even_when_listed(self) -> None:
        store = FakeSourceStore()
        store.add(set_id="prot", document_id="d", document=FakeDocument("h", users=(LOCAL_PRINCIPAL,)))
        builder = _builder(
            resolver=_Resolver(derivatives=[_derivative("prot", acl=AclState.PROTECTED)]), membership=store
        )

        envelope = builder.build(library_id=LIBRARY, caller=LOCAL_PRINCIPAL, deadline=CallDeadline.start())

        assert dict(_only_scope(envelope).grants[0].documents) == {}

    def test_open_set_keeps_every_document_whatever_its_users(self) -> None:
        store = _store(open={"a": "h1"})
        store.sets["open"]["a"] = FakeDocument("h1", users=("other",))

        scope = _only_scope(_build(store, _derivative("open")))

        assert dict(scope.grants[0].documents) == {"a": "content:h1"}

    def test_protected_document_without_a_revision_is_dropped_when_the_caller_is_not_listed(self) -> None:
        _, scope = self._protected_scope(
            listed=FakeDocument(None, users=(CALLER,)), hidden=FakeDocument(None, users=())
        )

        assert dict(scope.grants[0].documents) == {"listed": None}

    def test_users_are_requested_only_for_protected_sets(self) -> None:
        store = _store(open={"a": "h1"}, prot={"b": "h2"})

        _build(store, _derivative("open"), _derivative("prot", acl=AclState.PROTECTED))

        assert store.users_requested == {"open": False, "prot": True}

    def test_revoked_caller_is_dropped_from_the_next_scope_build(self) -> None:
        store, first = self._protected_scope(a=FakeDocument("h1", users=(CALLER,)))
        store.sets["prot"]["a"] = FakeDocument("h1", users=("other",))

        second = _only_scope(_build(store, _derivative("prot", acl=AclState.PROTECTED)))

        assert dict(first.grants[0].documents) == {"a": "content:h1"}
        assert dict(second.grants[0].documents) == {}
