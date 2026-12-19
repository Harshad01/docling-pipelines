# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Process-local namespace locks shared by every graph backend.

The lock is a plain mutex of this process. It is not a lease, and it does not protect a store that other
processes or hosts write to.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

# Internal bound, deliberately not a node setting.
LOCK_TIMEOUT_SECONDS = 300.0

_registry_guard = threading.Lock()
_locks: dict[tuple[str, ...], threading.RLock] = {}


class GraphLockTimeout(RuntimeError):
    """The namespace lock stayed with another writer for the whole wait."""


def get_namespace_lock(*, store_identity: tuple[str, ...], namespace: str) -> threading.RLock:
    """Return the lock of a namespace in a store. Equal identities share one lock, different stores never do."""
    key = (*store_identity, namespace)
    with _registry_guard:
        return _locks.setdefault(key, threading.RLock())


@contextmanager
def held(*, lock: threading.RLock) -> Iterator[None]:
    """Hold `lock` for the block, or raise `GraphLockTimeout` after `LOCK_TIMEOUT_SECONDS`."""
    if not lock.acquire(timeout=LOCK_TIMEOUT_SECONDS):
        msg = "Timed out waiting for the graph namespace lock"
        raise GraphLockTimeout(msg)
    try:
        yield
    finally:
        lock.release()
