# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""String manipulation and processing utilities."""

import json
import re


def split_text_into_chunks(*, text: str, min_size: int = 3000, max_size: int = 4000) -> list[str]:
    """
    Split text into chunks at blank lines.

    The chunks joined together give the text again, so a position in a chunk can be moved to the text.

    Args:
        text: Text to split
        min_size: Minimum chunk size in characters (default: 3000)
        max_size: Maximum chunk size in characters (default: 4000)

    Returns:
        List of text chunks
    """
    if not text.strip():
        return []

    chunks = []
    chunk_start = paragraph_start = 0
    length = 0  # Counts every blank line as two characters, so extra blank lines do not move a boundary.
    blank_lines = [match.span() for match in re.finditer(r"\n\s*\n", text)]
    for paragraph_end, next_paragraph in [*blank_lines, (len(text), len(text))]:
        paragraph_length = paragraph_end - paragraph_start
        candidate = length + 2 + paragraph_length if length else paragraph_length
        if candidate <= max_size:
            length = candidate
        elif length >= min_size:
            chunks.append(text[chunk_start:paragraph_start])
            chunk_start, length = paragraph_start, paragraph_length
        else:
            # A chunk that is still too small takes the paragraph anyway, so paragraphs are never cut.
            chunks.append(text[chunk_start:next_paragraph])
            chunk_start, length = next_paragraph, 0
        paragraph_start = next_paragraph

    if chunk_start < len(text):
        chunks.append(text[chunk_start:])
    return chunks


def get_truncated_text(*, text_string: str, n_chars: int = 1000, n_json_entries: int = 4):
    """
    Truncates the input string based on its content:
    1. If it's plain text, returns the first `n_chars` characters.
    2. If it's a JSON list of dicts, returns a truncated JSON string with first `n_json_entries`.
    3. If it's a JSON list of other types, returns the first `n_chars` of the original string.
    4. If it's a single JSON object or invalid JSON, returns the first `n_chars` of the original string.
    5. If input is not a string, returns it as-is.

    Args:
        text_string (str): The input string.
        n_chars (int): The number of characters (for text) or records (for JSON arrays) to return.
        n_json_entries (int): The number of JSON entries to return from an array of JSON objects

    Returns:
        str: A new string containing only the first n_lines or first n_records for JSON arrays.
    """
    if not isinstance(text_string, str):
        return text_string  # Return non-string input as-is

    try:
        parsed = json.loads(text_string)

        if isinstance(parsed, list) and all(isinstance(item, dict) for item in parsed):
            # Truncate the list and re-serialize to JSON string
            truncated_list = parsed[:n_json_entries]
            return json.dumps(truncated_list)
        # Return original string truncated to n_chars
        return text_string[:n_chars]

    except (json.JSONDecodeError, TypeError):
        return text_string[:n_chars]


def escape_query_value(value: str) -> str:
    """
    Escape special characters in a value for use in Lucene-style search queries.
    Escapes backslashes and quotes, then wraps the value in quotes.

    Args:
        value: The value to escape

    Returns:
        The escaped and quoted value safe for use in search queries

    Example:
        >>> escape_query_value("Flow: Test 2024-01-01T12:00:00Z")
        '"Flow: Test 2024-01-01T12:00:00Z"'
    """
    escaped_value = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped_value}"'


def trim_whitespace_span(*, text: str, start: int, end: int) -> tuple[int, int]:
    """Move a ``[start, end)`` span inward past leading and trailing whitespace.

    The text is never modified, so ``text[new_start:new_end]`` is always a substring
    of ``text[start:end]``.  A whitespace-only span collapses to ``new_start == new_end``.

    Args:
        text: Source text the offsets point into.
        start: Span start offset (inclusive).
        end: Span end offset (exclusive).

    Returns:
        The trimmed ``(start, end)`` offsets.
    """
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def is_null_or_empty(value: str | None) -> bool:
    """
    Mimic Guava Strings.isNullOrEmpty (no trimming).

    Args:
        value: String to check

    Returns:
        True if value is None or empty string, False otherwise
    """
    return value is None or value == ""
