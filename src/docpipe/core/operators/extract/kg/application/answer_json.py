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
    return [entry for entry in entries if isinstance(entry, dict)]


def read_object(*, text: str) -> dict[str, Any]:
    """Return the JSON object of an answer. Text before and after it, such as a code fence, is ignored.

    Raises:
        ResponseError: When there is no complete object, for example because the answer was cut off.
    """
    try:
        found = json.loads(text[text.find("{") : text.rfind("}") + 1], strict=False)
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
    """Return the objects of a nested list, or an empty list when there are none."""
    value = entry.get(key)
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []
