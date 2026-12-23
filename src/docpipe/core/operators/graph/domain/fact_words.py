# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""How a search text becomes words, and how much a word counts. Shared by both graph readers."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Sequence

MAX_SEARCH_WORDS = 16

# Punctuation that stays inside an identifier or a number, as in `NW-2025/17`, `1,143.24` or `a.b@c`.
_JOINERS = "-./:,&#@+'\u2019"
# Letters, digits, marks and the underscore. DuckDB (RE2) and Neo4j (Java) read these classes the same way.
_WORD_CLASS = r"\p{L}\p{N}\p{M}_"
# Thai to Myanmar, Khmer, Japanese kana and the Chinese characters: scripts that put no space between words.
_UNSPACED = re.compile(
    "[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]+"
)
_MIN_LATIN_WORD = 3


def search_words(*, text: str) -> tuple[str, ...]:
    """Return the distinct words to search for: identifiers first, then longer words, at most `MAX_SEARCH_WORDS`."""
    words: dict[str, None] = {}
    for token in "".join(c if _is_word_character(c) or c in _JOINERS else " " for c in text.lower()).split():
        token = token.strip(_JOINERS)
        if any(c.isdigit() for c in token):
            words.setdefault(token)
            continue
        for part in re.split(f"[{re.escape(_JOINERS)}]+", token):
            words.update(dict.fromkeys(_split_unspaced(word=part)))
    ordered = sorted(words, key=lambda word: (not any(c.isdigit() for c in word), -len(word)))
    return tuple(ordered[:MAX_SEARCH_WORDS])


def word_pattern(*, word: str) -> str:
    """Return a regular expression that finds the word as a whole, or anywhere for a script without spaces."""
    if _UNSPACED.fullmatch(word):
        return word
    return f"(?:^|[^{_WORD_CLASS}]){re.escape(word)}(?:[^{_WORD_CLASS}]|$)"


def word_weights(*, total: int, counts: Sequence[int]) -> list[float]:
    """Weigh each word by how few of the `total` visible facts hold it."""
    return [math.log(1 + (total - count + 0.5) / (count + 0.5)) for count in counts]


def _is_word_character(character: str) -> bool:
    return character == "_" or unicodedata.category(character)[0] in "LNM"


def _split_unspaced(*, word: str) -> list[str]:
    """Cut runs of a script without spaces into character pairs and keep the other parts whole."""
    parts: list[str] = []
    position = 0
    for run in _UNSPACED.finditer(word):
        parts.append(word[position : run.start()])
        characters = run.group()
        parts.extend(characters[i : i + 2] for i in range(max(1, len(characters) - 1)))
        position = run.end()
    parts.append(word[position:])
    return [part for part in parts if part and not (part.isascii() and len(part) < _MIN_LATIN_WORD)]
