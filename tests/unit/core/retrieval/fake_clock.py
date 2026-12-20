# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fake clock helper for retrieval tests."""


class FakeClock:
    """Controllable monotonic clock for testing TTL and elapsed run time."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, *, seconds: float) -> None:
        self.now += seconds
