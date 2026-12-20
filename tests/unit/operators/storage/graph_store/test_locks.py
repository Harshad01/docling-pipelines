# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Process-local namespace locks."""

import threading

import pytest

from docpipe.core.operators.graph.adapters import locks
from docpipe.core.operators.graph.adapters.locks import GraphLockTimeout, get_namespace_lock, held


def test_equal_store_and_namespace_share_one_lock():
    assert get_namespace_lock(store_identity=("file", "a"), namespace="n") is get_namespace_lock(
        store_identity=("file", "a"), namespace="n"
    )


def test_different_stores_or_namespaces_never_share_a_lock():
    base = get_namespace_lock(store_identity=("file", "a"), namespace="n")

    assert base is not get_namespace_lock(store_identity=("file", "b"), namespace="n")
    assert base is not get_namespace_lock(store_identity=("neo4j", "a"), namespace="n")
    assert base is not get_namespace_lock(store_identity=("file", "a"), namespace="m")


def test_a_second_writer_waits_until_the_first_leaves():
    lock = get_namespace_lock(store_identity=("file", "serial"), namespace="n")
    order: list[str] = []
    entered = threading.Event()

    def other_writer():
        entered.wait()
        with held(lock=lock):
            order.append("second")

    thread = threading.Thread(target=other_writer)
    thread.start()
    with held(lock=lock):
        entered.set()
        thread.join(timeout=0.2)
        order.append("first")
    thread.join(timeout=5)

    assert order == ["first", "second"]


def test_waiting_longer_than_the_bound_raises(monkeypatch):
    monkeypatch.setattr(locks, "LOCK_TIMEOUT_SECONDS", 0.05)
    lock = get_namespace_lock(store_identity=("file", "timeout"), namespace="n")
    release = threading.Event()
    holding = threading.Event()

    def holder():
        with held(lock=lock):
            holding.set()
            release.wait(timeout=5)

    thread = threading.Thread(target=holder)
    thread.start()
    holding.wait(timeout=5)
    try:
        with pytest.raises(GraphLockTimeout), held(lock=lock):
            pass
    finally:
        release.set()
        thread.join(timeout=5)
