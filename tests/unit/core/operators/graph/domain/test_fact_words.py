# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""How a search text becomes words and patterns."""

import duckdb
import pytest

from docpipe.core.operators.graph.domain.fact_words import (
    MAX_SEARCH_WORDS,
    search_words,
    word_pattern,
    word_weights,
)


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("What is the tax ID 998-99-5253?", {"998-99-5253", "what", "the", "tax"}),
        ("Total: 1,143.24, due 2025-07-22.", {"1,143.24", "2025-07-22", "total", "due"}),
        ("supplier-managed (stock)", {"supplier", "managed", "stock"}),
        ("契約番号", {"契約", "約番", "番号"}),
        ("कंपनी का नाम", {"कंपनी", "का", "नाम"}),
        ("( * \\ % . - ,", set()),
        ("", set()),
    ],
)
def test_words_of_a_text(text, words):
    assert set(search_words(text=text)) == words


def test_a_long_question_keeps_identifiers_and_long_words():
    text = " ".join(["INV-12", *(f"word{'x' * n}" for n in range(40))])

    words = search_words(text=text)

    assert len(words) == MAX_SEARCH_WORDS
    assert words[0] == "inv-12"
    assert min(len(word) for word in words[1:]) > 20


@pytest.mark.parametrize(
    ("word", "text", "found"),
    [
        ("inv-12", "Invoice INV-12 is due", True),
        ("inv-12", "Invoice INV-123 is due", False),
        ("2025/17", "Invoice NW-2025/17 is due", True),
        ("art", "Either party may end it", False),
        ("a.b", "axb", False),
        ("übung", "Die ÜBUNG endet", True),
        ("契約", "本契約は東京で", True),
        ("कंपनी", "यह कंपनी है", True),
    ],
)
def test_a_pattern_finds_the_whole_word(word, text, found):
    (result,) = duckdb.execute("SELECT regexp_matches(lower(?), ?)", [text, word_pattern(word=word)]).fetchone()

    assert result is found


def test_a_word_of_every_fact_weighs_almost_nothing():
    common, rare = word_weights(total=1000, counts=[1000, 1])

    assert common < 0.001 < 6 < rare
