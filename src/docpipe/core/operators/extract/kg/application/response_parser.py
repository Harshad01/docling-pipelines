# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Strict parser of the line-oriented model answers shared by the five prompts.

One record per line, fields separated by `|`, only the last field may contain `|`, and the answer ends with `END`.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

END_LINE = "END"


class ResponseError(ValueError):
    """The model answer breaks the response grammar. The text is safe to store: it never quotes the answer."""


@dataclass(frozen=True)
class RecordSpec:
    """Field layout of one record tag: how many fields it has and which may be empty or missing."""

    count: int
    optional: frozenset[int] = field(default_factory=frozenset)
    min_count: int | None = None

    @property
    def fewest(self) -> int:
        """Fewest fields a line may have; trailing optional fields may be left out."""
        return self.count if self.min_count is None else self.min_count


@dataclass(frozen=True)
class Record:
    """One parsed answer line."""

    tag: str
    fields: tuple[str, ...]


def split_records(*, text: str, specs: Mapping[str, RecordSpec]) -> list[Record]:
    """Split an answer into records.

    Raises:
        ResponseError: On an unknown tag, a wrong field count, an empty required field, stray prose or a missing END.
    """
    records: list[Record] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line == END_LINE:
            return records
        tag, _, rest = line.partition("|")
        spec = specs.get(tag)
        if spec is None:
            msg = "Answer has a line that is not a record"
            raise ResponseError(msg)
        fields = tuple(part.strip() for part in rest.split("|", spec.count - 1))
        if len(fields) < spec.fewest or any(
            not value for index, value in enumerate(fields) if index not in spec.optional
        ):
            msg = f"Record {tag} has a wrong field count or an empty field"
            raise ResponseError(msg)
        fields += ("",) * (spec.count - len(fields))
        records.append(Record(tag=tag, fields=fields))
    msg = "Answer has no END line, so it was probably cut off"
    raise ResponseError(msg)


def unquote(value: str) -> str:
    """Remove the outer pair of double quotes of a quote field. Inner quotes stay."""
    if len(value) < 2 or not (value.startswith('"') and value.endswith('"')):
        msg = "Quote field is not wrapped in double quotes"
        raise ResponseError(msg)
    return value[1:-1]


def to_int(value: str) -> int:
    """Read a chunk number."""
    if not re.fullmatch(r"\d+", value):
        msg = "Chunk number is not a whole number"
        raise ResponseError(msg)
    return int(value)
