# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The rules that decide what a caller may read from an attachment."""

from __future__ import annotations

from collections.abc import Mapping

from docpipe.core.operators.graph.domain.ports.library_membership import MemberDocument


def caller_is_listed(
    *, caller: str, allowed_users: tuple[str, ...] | None, reserved_principals: frozenset[str]
) -> bool:
    """An empty or missing list denies, and so does a reserved principal even when listed."""
    if not allowed_users:
        return False
    return caller in allowed_users and caller not in reserved_principals


def visible_revisions(
    *, members: Mapping[str, MemberDocument], protected: bool, caller: str, reserved_principals: frozenset[str]
) -> dict[str, str | None]:
    """The revision of every document of an open set, or of the caller's documents of a protected set."""
    return {
        document_id: member.revision
        for document_id, member in members.items()
        if not protected
        or caller_is_listed(caller=caller, allowed_users=member.allowed_users, reserved_principals=reserved_principals)
    }
