# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A compact notation for model answers, one record per line, so a test shows its answer at a glance.

    ENTITY|<id>|<chunk>|<name>|<type>|"<quote>"      ALIAS|<id>|<chunk>|<short name>|<full name>|"<quote>"
    PARTY|<id>|<chunk>|<role>|"<quote>"              FACT|<id>|<chunk>|<predicate>|<statement>|"<quote>"
    ROLE|<fact>|<role>|<entity id>                   DETAIL|<fact>|<key>|<value>
    TIME|<fact>|<time>                               NONE|<chunk>
    KEEP|<id>|<type>   DROP|<id>|<reason>            SHAPE|<table>|<shape>|<earlier table>
    KIND|<kind>  TITLE|<title>  SUMMARY|<sentence>   PARTY|<entity id>  DATE|<fact id>

It ends with END. The model answers with the JSON object that `as_json` makes of it.
"""

import json
from typing import Any


def as_json(*, kind: str, notation: str) -> str:
    """Return the JSON answer of a notation. Any other text, such as a malformed answer, is returned as it is."""
    lines = [line.split("|") for line in notation.strip().splitlines()]
    if not lines or lines.pop() != ["END"]:
        return notation
    build = {"extraction": _extraction, "admission": _admission, "table_shape": _tables, "card": _card}[kind]
    return json.dumps(build(lines), ensure_ascii=False)


def _extraction(lines: list[list[str]]) -> dict[str, Any]:
    chunks: dict[int, dict[str, Any]] = {}
    names = {line[1]: line[3] for line in lines if line[0] == "ENTITY"}
    facts: dict[str, dict[str, Any]] = {}

    def chunk(number: str) -> dict[str, Any]:
        empty = {"chunk": int(number), "entities": [], "aliases": [], "parties": [], "facts": []}
        return chunks.setdefault(int(number), empty)

    for tag, ref, *rest in lines:
        last = "|".join(rest[1:])
        if tag == "NONE":
            chunk(ref)
        elif tag == "ENTITY":
            entity = {"name": rest[1], "type": rest[2], "quote": _quote(rest[3:])}
            chunk(rest[0])["entities"].append(entity)
        elif tag == "ALIAS":
            alias = {"short_name": rest[1], "full_name": rest[2], "quote": _quote(rest[3:])}
            chunk(rest[0])["aliases"].append(alias)
        elif tag == "PARTY":
            chunk(rest[0])["parties"].append({"name": names[ref], "role": rest[1], "quote": _quote(rest[2:])})
        elif tag == "FACT":
            facts[ref] = {"quote": _quote(rest[3:]), "predicate": rest[1], "statement": rest[2]}
            facts[ref] |= {"participants": [], "values": [], "time": ""}
            chunk(rest[0])["facts"].append(facts[ref])
        elif tag == "ROLE":
            facts[ref]["participants"].append({"role": rest[0], "name": names.get(rest[1], rest[1])})
        elif tag == "DETAIL":
            facts[ref]["values"].append({"key": rest[0], "value": last})
        elif tag == "TIME":
            facts[ref]["time"] = rest[0]
    return {"chunks": list(chunks.values())}


def _quote(parts: list[str]) -> str:
    return "|".join(parts)[1:-1]


def _admission(lines: list[list[str]]) -> dict[str, Any]:
    decisions = []
    for tag, name, *rest in lines:
        text = rest[0] if rest else ""
        keep = tag == "KEEP"
        decisions.append({"id": name, "keep": keep, "type": text if keep else "", "reason": "" if keep else text})
    return {"decisions": decisions}


def _tables(lines: list[list[str]]) -> dict[str, Any]:
    return {
        "tables": [
            {"id": table, "shape": shape, "continues": target[0] if target else ""}
            for _, table, shape, *target in lines
        ]
    }


def _card(lines: list[list[str]]) -> dict[str, Any]:
    card: dict[str, Any] = {"kind": "", "title": "", "summary": "", "party_ids": [], "date_ids": []}
    for tag, value in lines:
        if tag in ("PARTY", "DATE"):
            card[f"{tag.lower()}_ids"].append(value)
        else:
            card[tag.lower()] = value
    return card
