# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The one rule that decides whether a caller is listed on a protected attachment."""

from __future__ import annotations


def caller_is_listed(
    *, caller: str, allowed_users: tuple[str, ...] | None, reserved_principals: frozenset[str]
) -> bool:
    """An empty or missing list denies, and so does a reserved principal even when listed."""
    if not allowed_users:
        return False
    return caller in allowed_users and caller not in reserved_principals
