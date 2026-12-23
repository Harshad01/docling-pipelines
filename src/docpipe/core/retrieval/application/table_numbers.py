# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Reads numbers and their units from table text without guessing the number format."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

# Longer text or more digits is no amount. The digits also fit Decimal's default precision without rounding.
_MAX_TEXT_LENGTH = 60
_MAX_DIGITS = 28
_CURRENCY = "$€£¥₹₩₽₺₪₫₴₦฿¢"
_UNIT = rf"[^\W\d_]{{0,3}}[{_CURRENCY}]|[^\W\d_]{{1,8}}|[%‰°]"
_SIGN = r"[-+\u2212]"  # \u2212 is the typographic minus sign
_APOSTROPHES = r"'\u2019"
_QUANTITY = re.compile(
    rf"(?P<open>\()?\s*(?P<sign>{_SIGN})?\s*(?P<before>{_UNIT})?\s*(?P<inner_sign>{_SIGN})?\s*"
    rf"(?P<digits>[.,]?\d(?:[\d.,{_APOSTROPHES}\s]*\d)?)\s*(?P<after>{_UNIT})?\s*(?P<close>\))?"
)


def _format(*, mark: str, group: str) -> re.Pattern[str]:
    """Digits with one decimal mark; digit groups all use the same separator and hold three digits."""
    grouped = rf"[1-9]\d{{0,2}}(?P<sep>[{group}{_APOSTROPHES}\s])\d{{3}}(?:(?P=sep)\d{{3}})*"
    return re.compile(rf"(?P<whole>{grouped}|\d+)?(?:[{mark}](?P<fraction>\d+))?")


_FORMATS = {".": _format(mark=".", group=","), ",": _format(mark=",", group=".")}


@dataclass(frozen=True, kw_only=True)
class Quantity:
    """An exact number and the currency sign, percent sign or word written next to it."""

    value: Decimal
    unit: str


def decimal_mark(*, texts: Iterable[str]) -> str | None:
    """The decimal mark that the unambiguous numbers of a table agree on, or None."""
    marks: set[str] = set()
    for text in texts:
        match = _match(text=text)
        if match and any(mark in match["digits"] for mark in _FORMATS):
            readings = _readings(digits=match["digits"])
            if len(readings) == 1:
                marks.update(readings)
    return marks.pop() if len(marks) == 1 else None


def read_quantity(*, text: str, mark: str | None) -> Quantity | None:
    """Read one number, or None when the text is not a number or could mean two different ones.

    ``mark`` settles text such as "1,234", which is 1234 or 1.234 depending on the table's format.
    """
    match = _match(text=text)
    if match is None:
        return None
    readings = _readings(digits=match["digits"])
    if len(set(readings.values())) == 1:
        value = next(iter(readings.values()))
    elif mark in readings:
        value = readings[mark]
    else:
        return None
    # Accounting tables write negative amounts in parentheses.
    negative = bool(match["open"]) or bool({match["sign"], match["inner_sign"]} & {"-", "\u2212"})
    unit = " ".join(part for part in (match["before"], match["after"]) if part)
    return Quantity(value=value.copy_negate() if negative else value, unit=unit)


def _match(*, text: str) -> re.Match[str] | None:
    """The parts of a number, or None when the text is too long, has one parenthesis only or two signs."""
    if len(text) > _MAX_TEXT_LENGTH or sum(character.isdigit() for character in text) > _MAX_DIGITS:
        return None
    match = _QUANTITY.fullmatch(text)
    if match is None or bool(match["open"]) != bool(match["close"]) or (match["sign"] and match["inner_sign"]):
        return None
    return match


def _readings(*, digits: str) -> dict[str, Decimal]:
    """The value under each decimal mark that fits the digits."""
    readings = {}
    for mark, pattern in _FORMATS.items():
        if match := pattern.fullmatch(digits):
            whole = re.sub(r"\D", "", match["whole"] or "0")
            readings[mark] = Decimal(f"{whole}.{match['fraction'] or '0'}" if match["fraction"] else whole)
    return readings
