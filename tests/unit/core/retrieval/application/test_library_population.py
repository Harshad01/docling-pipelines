# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for which documents of a library a caller may read, and their counts."""

from dataclasses import replace

import pytest

from docpipe.core.assets.derivatives.domain.models.derivative import AclState
from docpipe.core.operators.graph.domain.read_contract import CallDeadline
from docpipe.core.retrieval.application import library_population
from docpipe.core.retrieval.application.library_population import LibraryPopulation, LibraryPopulationReader
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from tests.unit.core.retrieval.application.table_fakes import FakeTableStore
from tests.unit.core.retrieval.vector_fakes import CALLER, LOCAL_PRINCIPAL, FakeResolver, derivative


def read(*, store: FakeTableStore, resolver: FakeResolver, caller: str = CALLER, remaining: float | None = None):
    reader = LibraryPopulationReader(
        resolver=resolver, membership=store, reserved_principals=frozenset({LOCAL_PRINCIPAL})
    )
    return reader.read(library_id="lib-1", caller=caller, deadline=CallDeadline.start(remaining_seconds=remaining))


def two_sets() -> FakeResolver:
    return FakeResolver(derivative(set_id="set-1"), derivative(set_id="set-2"))


def ids(population: LibraryPopulation) -> list[str]:
    return [document.document_id for document in population.documents]


def test_a_document_in_two_sets_is_counted_in_each_set_and_once_in_the_library():
    store = FakeTableStore()
    for document_id in ("a", "b", "shared"):
        store.put(document_id, set_id="set-1")
    for document_id in ("shared", "c"):
        store.put(document_id, set_id="set-2")

    population = read(store=store, resolver=two_sets())

    assert (population.set_counts, population.document_count) == ({"set-1": 3, "set-2": 2}, 4)
    assert sorted(ids(population)) == ["a", "b", "c", "shared"]
    assert population.reasons == ()


def test_a_document_with_two_revisions_counts_once_and_is_set_aside():
    store = FakeTableStore()
    store.put("a", set_id="set-1", revision="h1")
    store.put("a", set_id="set-2", revision="h2")

    population = read(store=store, resolver=two_sets())

    assert (population.document_count, population.documents) == (1, ())
    assert population.conflicting_ids == {"a"}


def test_only_documents_that_list_the_caller_count_in_a_protected_set():
    store = FakeTableStore()
    store.put("mine", users=(CALLER, "bob"))
    store.put("theirs", users=("bob",))
    store.put("nobody", users=())
    store.put("unlisted", users=None)

    population = read(store=store, resolver=FakeResolver(derivative(protected=True)))

    assert (ids(population), population.document_count) == (["mine"], 1)
    assert (population.set_counts, population.reasons) == ({"set-1": 1}, ())


def test_the_reserved_local_principal_reads_nothing_from_a_protected_set():
    store = FakeTableStore()
    store.put("a", users=(LOCAL_PRINCIPAL,))

    population = read(store=store, resolver=FakeResolver(derivative(protected=True)), caller=LOCAL_PRINCIPAL)

    assert population.document_count == 0


def test_a_set_in_an_unknown_access_state_has_no_count_and_is_never_listed():
    store = FakeTableStore()
    store.put("a", set_id="set-1")
    store.put("b", set_id="set-2")
    unknown = replace(derivative(set_id="set-2"), acl_state=AclState.UNKNOWN)

    population = read(store=store, resolver=FakeResolver(derivative(set_id="set-1"), unknown))

    assert (population.set_counts, population.document_count) == ({"set-1": 1, "set-2": None}, None)
    assert (ids(population), population.reasons) == (["a"], ("unavailable",))
    assert store.inventory_calls == ["set-1"]


def test_a_set_that_cannot_be_listed_does_not_hide_the_others():
    store = FakeTableStore()
    store.put("a", set_id="set-1")
    store.broken_sets.add("set-2")

    population = read(store=store, resolver=two_sets())

    assert (ids(population), population.document_count, population.reasons) == (["a"], None, ("unavailable",))


def test_an_empty_library_has_zero_documents():
    store = FakeTableStore()
    store.sets["set-1"] = {}

    population = read(store=store, resolver=FakeResolver(derivative()))

    assert (population.document_count, population.reasons) == (0, ())


@pytest.mark.parametrize(("bound", "reasons"), [(3, ()), (2, ("candidate_limit",))])
def test_the_bound_counts_all_sets_together(monkeypatch, bound, reasons):
    monkeypatch.setattr(library_population, "MAX_POPULATION_DOCUMENTS", bound)
    store = FakeTableStore()
    for document_id, set_id in (("a", "set-1"), ("b", "set-1"), ("c", "set-2")):
        store.put(document_id, set_id=set_id)

    population = read(store=store, resolver=two_sets())

    assert population.reasons == reasons
    if reasons:
        assert (population.documents, population.document_count) == ((), None)
        assert population.set_counts == {"set-1": None, "set-2": None}


def test_an_expired_deadline_and_an_unresolvable_library_are_reasons_and_not_errors():
    class BrokenResolver(FakeResolver):
        def list_for_library(self, *, library_id):
            raise DocpipeException("store down")

    store = FakeTableStore()
    store.broken_sets.add("set-1")

    assert read(store=store, resolver=FakeResolver(derivative()), remaining=0).reasons == ("deadline",)
    assert read(store=store, resolver=BrokenResolver()).reasons == ("unavailable",)
