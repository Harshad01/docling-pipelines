# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The JSON schemas of the four model answers.

Every property is required and no other is allowed, because strict providers accept only such schemas. A field without
a value is therefore an empty string.
"""

from typing import Any

DROP_REASONS = ("label", "value", "blank", "reference")
SHAPE_HEADED = "headed"
SHAPE_LABEL_VALUE = "label_value"
SHAPE_CONTINUES = "continues"
SHAPE_UNCERTAIN = "uncertain"
SHAPES = (SHAPE_HEADED, SHAPE_LABEL_VALUE, SHAPE_CONTINUES, SHAPE_UNCERTAIN)

_TEXT = {"type": "string"}


def _object(**properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _list(item: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": item}


def _response_format(*, name: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}


# The quote comes first in a fact, so the statement is written after its support was chosen.
_FACT = _object(
    quote=_TEXT,
    predicate=_TEXT,
    statement=_TEXT,
    participants=_list(_object(role=_TEXT, name=_TEXT)),
    values=_list(_object(key=_TEXT, value=_TEXT)),
    time=_TEXT,
)
_CHUNK = _object(
    chunk={"type": "integer"},
    entities=_list(_object(name=_TEXT, type=_TEXT, quote=_TEXT)),
    aliases=_list(_object(short_name=_TEXT, full_name=_TEXT, quote=_TEXT)),
    parties=_list(_object(name=_TEXT, role=_TEXT, quote=_TEXT)),
    facts=_list(_FACT),
)

EXTRACTION_FORMAT = _response_format(name="extraction", schema=_object(chunks=_list(_CHUNK)))
ADMISSION_FORMAT = _response_format(
    name="admission",
    schema=_object(
        decisions=_list(
            _object(
                id=_TEXT, keep={"type": "boolean"}, type=_TEXT, reason={"type": "string", "enum": ["", *DROP_REASONS]}
            )
        )
    ),
)
TABLE_SHAPE_FORMAT = _response_format(
    name="table_shapes",
    schema=_object(tables=_list(_object(id=_TEXT, shape={"type": "string", "enum": list(SHAPES)}, continues=_TEXT))),
)
CARD_FORMAT = _response_format(
    name="document_card",
    schema=_object(kind=_TEXT, title=_TEXT, summary=_TEXT, party_ids=_list(_TEXT), date_ids=_list(_TEXT)),
)
