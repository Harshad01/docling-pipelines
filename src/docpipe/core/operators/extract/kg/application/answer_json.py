# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Reading of the JSON object a model answers with.

A provider that enforces the schema returns exactly the object. One that does not may wrap it in text or leave fields
out, so every value is read defensively and an unusable one reads as empty.
"""

import json
from typing import Any


class ResponseError(ValueError):
    """An answer that cannot be used as a whole."""


def read_entries(*, text: str, key: str) -> list[dict[str, Any]]:
    """Return the list of entries under `key` of the answer's object.

    Raises:
        ResponseError: When the answer holds no complete object with that list.
    """
    entries = read_object(text=text).get(key)
    if not isinstance(entries, list):
        msg = f"Answer has no {key} list"
        raise ResponseError(msg)
    return _as_objects(entries)


def read_object(*, text: str) -> dict[str, Any]:
    """Return the first JSON object of an answer. Text before and after it, such as a code fence, is ignored.

    Raises:
        ResponseError: When there is no complete object, for example because the answer was cut off.
    """
    try:
        found, _ = json.JSONDecoder(strict=False).raw_decode(text[text.find("{") :])
    except ValueError:
        msg = "Answer is no complete JSON object, so it was probably cut off"
        raise ResponseError(msg) from None
    if not isinstance(found, dict):
        msg = "Answer is no JSON object"
        raise ResponseError(msg)
    return found


def text_of(*, entry: dict[str, Any], key: str) -> str:
    """Return a field as text on one line, or an empty string when it is missing or no plain value."""
    value = entry.get(key)
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        return ""
    return " ".join(str(value).split())


def entries_of(*, entry: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """Return the entries of a nested list, or an empty list when there is none."""
    value = entry.get(key)
    return _as_objects(value) if isinstance(value, list) else []


def _as_objects(entries: list[Any]) -> list[dict[str, Any]]:
    """Replace each entry that is no object by an empty one, so the caller counts it like any incomplete entry."""
    return [entry if isinstance(entry, dict) else {} for entry in entries]
