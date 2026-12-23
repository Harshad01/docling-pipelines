# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Code-only check that every number and date a fact asserts occurs, by value, in its supporting quote.

Numbers compare as exact decimals and dates by calendar component. Nothing is rounded, converted or
inferred, and no model is called. Original texts are never rewritten.
"""

import calendar
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cache

from babel.dates import get_month_names
from babel.localedata import locale_identifiers
from babel.numbers import list_currencies

PASSED = "passed"
NOT_IN_QUOTE = "value_not_in_quote"
UNCHECKABLE = "value_uncheckable"

KIND_NUMBER = "number"
KIND_DATE = "date"

_CURRENCY = "currency"
_PERCENT_SIGN = "%"
_PERCENT = "percent"
_MEASURE = "measure"

# shortcut: only English month names are normalized. Recognize other month names so their dates stay uncheckable.
_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        start=1,
    )
    for name in names
}
_MONTH = r"(?P<month>(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?))"
_ORDINAL = r"(?:st|nd|rd|th)?"
# A day, a month word and a year, with or without a short connector on each side of the month: "6 juin 2024", "6 de agosto de 2024".
_UNSUPPORTED_DATE = (
    r"(?<![\w.])(?P<unsupported>[0-9]{1,2}(?:er|\.)?[ \-]+"
    r"(?:[^\W\d_]{3,}\.?,?[ \-]+|[^\W\d_]{1,3}['\u2019 ] ?[^\W\d_]{3,}\.?,?[ \-]+[^\W\d_]{1,3}[ \-]+)[0-9]{4})(?![\w])"
)
_DATE_PATTERNS = (
    re.compile(r"(?<![\w.])(?P<iso_year>\d{4})-(?P<iso_month>\d{1,2})-(?P<iso_day>\d{1,2})(?![\w])", re.ASCII),
    re.compile(r"(?<![\w.])(?P<first>\d{1,2})[./-](?P<second>\d{1,2})[./-](?P<year>\d{4})(?![\w])", re.ASCII),
    re.compile(rf"(?<![\w.])(?P<day>\d{{1,2}}){_ORDINAL}[ \-]+{_MONTH}\.?,?[ \-]+(?P<year>\d{{4}})(?![\w])", re.ASCII),
    re.compile(rf"(?<![\w.]){_MONTH}\.?[ ]+(?P<day>\d{{1,2}}){_ORDINAL},?[ ]+(?P<year>\d{{4}})(?![\w])", re.ASCII),
    re.compile(rf"(?<![\w.]){_MONTH}\.?,?[ ]+(?P<year>\d{{4}})(?![\w])", re.ASCII),
    re.compile(rf"(?<![\w.])(?P<day>\d{{1,2}}){_ORDINAL}[ \-]+{_MONTH}(?![\w])", re.ASCII),
    re.compile(_UNSUPPORTED_DATE),
)
_YEAR = re.compile(r"\b[0-9]{4}\b")
_NUMBER = re.compile(r"(?<!\w)(?P<sign>[-+])?(?P<body>\d+(?:[.,]\d+)*)", re.ASCII)
_PREFIX_UNIT = re.compile(r"(?:(?P<symbol>[$€£¥₹])|(?P<code>[A-Z]{3}|Rs)\.?) ?$")
# In "12 in total", "in" is part of a phrase and carries no unit.
_SUFFIX_UNIT = re.compile(r"(?:/-)?(?P<percent>%)|(?!(?i: in\s+total)\b) ?(?P<word>[A-Za-z]{1,3})(?![A-Za-z])")
_SCALE = re.compile(r"(?:[KMBkmb]|bn|mn)(?![A-Za-z])|\s(?:thousand|million|billion|trillion|lakhs?|crores?)\b", re.I)
# Docling writes a table cell as "<row label>, <column> = <value>", so a numbered row starts with "3., ".
_ROW_LABEL_END = re.compile(r"\.,\s")
_CURRENCY_SYMBOLS = "$€£¥₹"
_CURRENCY_CODES = frozenset(list_currencies())
# shortcut: a word that is not listed is only compared with a word beside the quoted number, extend when units are missed.
_UNITS = frozenset(
    "nm mm cm dm m km ft yd mi ha ac ml cl dl l hl mg g kg t oz lb lbs ms s min h hr hrs "
    "w kw mw gw wh kwh mwh kj mj cal v kv mv ma hz khz mhz ghz pa kpa mpa bar psi kn mol kb mb gb tb".split()
)


@dataclass(frozen=True)
class Unit:
    """A currency or unit written next to a number."""

    kind: str
    token: str


@dataclass(frozen=True)
class NumberToken:
    """A number found in a text. `candidates` is None when the notation is not supported.

    `row_label` marks the number of a table row, which is no amount: it only matches the same digits.
    """

    raw: str
    candidates: tuple[Decimal | str, ...] | None
    unit: Unit | None
    scaled: bool
    row_label: bool
    start: int
    end: int


@dataclass(frozen=True)
class DateValue:
    """A calendar date at its stated precision; a missing component is None."""

    year: int | None
    month: int | None
    day: int | None


@dataclass(frozen=True)
class DateToken:
    """A date found in a text. `candidates` is empty when the date is invalid."""

    raw: str
    candidates: tuple[DateValue, ...]
    start: int
    end: int


@dataclass(frozen=True)
class Assertion:
    """One asserted payload field whose numbers and dates are checked."""

    field: str
    text: str


@dataclass(frozen=True)
class ValueCheck:
    """The outcome of checking one asserted number or date against one quote."""

    kind: str
    field: str
    asserted_literal: str
    candidates: tuple[str, ...]
    evidence_index: int
    result: str

    def as_diagnostic(self) -> dict[str, object]:
        """Return the JSON form stored in `diagnostics.value_checks`."""
        return {
            "kind": self.kind,
            "field": self.field,
            "asserted_literal": self.asserted_literal,
            "candidates": list(self.candidates),
            "evidence_index": self.evidence_index,
            "result": self.result,
        }


def check_values(*, assertions: Sequence[Assertion], quote: str, evidence_index: int) -> list[ValueCheck]:
    """Check every number and date of the assertions against one quote, with no help from other quotes."""
    quote_dates = find_dates(text=quote)
    quote_numbers = find_numbers(
        text=quote, skip=[(date.start, date.end) for date in quote_dates if not date.candidates]
    )
    checks = []
    for assertion in assertions:
        dates = find_dates(text=assertion.text)
        covered = [(date.start, date.end) for date in dates]
        for date in dates:
            result = _check_date(date=date, quote_dates=quote_dates)
            checks.append(
                _build_check(kind=KIND_DATE, assertion=assertion, token=date, result=result, index=evidence_index)
            )
        for number in find_numbers(text=assertion.text, skip=covered):
            result = _check_number(number=number, quote_numbers=quote_numbers)
            checks.append(
                _build_check(kind=KIND_NUMBER, assertion=assertion, token=number, result=result, index=evidence_index)
            )
    return checks


def flag_reasons(*, checks: Sequence[ValueCheck]) -> list[str]:
    """Return the flag reasons for the failed checks, each once, in a stable order."""
    results = {check.result for check in checks}
    return [reason for reason in (NOT_IN_QUOTE, UNCHECKABLE) if reason in results]


def find_numbers(*, text: str, skip: Sequence[tuple[int, int]] = ()) -> list[NumberToken]:
    """Find the numbers of a text outside the `skip` spans."""
    tokens = []
    for match in _NUMBER.finditer(text):
        start, end = match.start("sign") if match.group("sign") else match.start("body"), match.end("body")
        if any(start < skip_end and end > skip_start for skip_start, skip_end in skip):
            continue
        body = match.group("body")
        scaled = _SCALE.match(text, end) is not None
        tokens.append(
            NumberToken(
                raw=text[start:end],
                candidates=_with_sign(candidates=_number_candidates(body=body), negative=match.group("sign") == "-"),
                unit=None if scaled else _unit_near(text=text, start=start, end=end),
                scaled=scaled,
                row_label=_ROW_LABEL_END.match(text, end) is not None,
                start=start,
                end=end,
            )
        )
    return tokens


def find_dates(*, text: str) -> list[DateToken]:
    """Find the dates of a text. A span matched by an earlier pattern is not matched again."""
    found: list[DateToken] = []
    patterns = (*_DATE_PATTERNS, _localized_date_pattern()) if _YEAR.search(text) else _DATE_PATTERNS
    for pattern in patterns:
        for match in pattern.finditer(text):
            if any(match.start() < token.end and match.end() > token.start for token in found):
                continue
            found.append(
                DateToken(
                    raw=match.group(0),
                    candidates=_date_candidates(groups=match.groupdict()),
                    start=match.start(),
                    end=match.end(),
                )
            )
    return sorted(found, key=lambda token: token.start)


@cache
def _localized_date_pattern() -> re.Pattern[str]:
    """Recognize unsupported month-first dates using the base-language CLDR names."""
    months = {
        name.casefold()
        for locale in locale_identifiers()
        if "_" not in locale
        for month, name in get_month_names(locale=locale).items()
        if name != f"M{month:02d}"
    } - _MONTHS.keys()
    names = "|".join(re.escape(name) for name in sorted(months, key=lambda name: (-len(name), name)))
    return re.compile(
        rf"(?<!\w)(?P<unsupported>(?:{names}) +(?:[0-9]{{1,2}},? +|(?:de|del|of) +)?[0-9]{{4}})(?!\w)", re.I
    )


def _build_check(
    *, kind: str, assertion: Assertion, token: NumberToken | DateToken, result: str, index: int
) -> ValueCheck:
    """Record one checked value with its normalized candidates."""
    if isinstance(token, NumberToken):
        candidates = tuple(str(candidate) for candidate in token.candidates or ())
    else:
        candidates = tuple(f"{c.year}-{c.month}-{c.day}" for c in token.candidates)
    return ValueCheck(
        kind=kind,
        field=assertion.field,
        asserted_literal=token.raw,
        candidates=candidates,
        evidence_index=index,
        result=result,
    )


def _check_number(*, number: NumberToken, quote_numbers: Sequence[NumberToken]) -> str:
    """Compare one asserted number with the numbers of the quote. A scaled quoted number ("5 million") matches no plain one."""
    if number.candidates is None or number.scaled:
        return UNCHECKABLE
    matches = [
        quoted
        for quoted in quote_numbers
        if quoted.candidates
        and not quoted.scaled
        and (not quoted.row_label or quoted.raw == number.raw)
        and any(own == other for own in number.candidates for other in quoted.candidates)
    ]
    if not matches:
        return (
            UNCHECKABLE if any(quoted.scaled or quoted.candidates is None for quoted in quote_numbers) else NOT_IN_QUOTE
        )
    return _check_unit(unit=number.unit, matches=matches)


def _check_unit(*, unit: Unit | None, matches: Sequence[NumberToken]) -> str:
    """Compare the currency or unit of an asserted number with the units beside its matching quoted numbers."""
    if unit is None:
        return PASSED
    quoted_units = [quoted.unit for quoted in matches if quoted.unit is not None and quoted.unit.kind == unit.kind]
    if any(quoted.token == unit.token for quoted in quoted_units):
        return PASSED
    if quoted_units:
        return NOT_IN_QUOTE
    # In "905-82-5399 and IBAN" the word after the number belongs to the sentence and is no unit.
    is_word = unit.kind == _MEASURE and unit.token not in _UNITS
    return PASSED if is_word and any(quoted.unit is None for quoted in matches) else UNCHECKABLE


def _check_date(*, date: DateToken, quote_dates: Sequence[DateToken]) -> str:
    """Compare one asserted date with the dates of the quote at the asserted precision."""
    if not date.candidates:
        return UNCHECKABLE
    for own in date.candidates:
        for quoted in quote_dates:
            if any(_covers(asserted=own, quoted=other) for other in quoted.candidates):
                return PASSED
    return NOT_IN_QUOTE


def _covers(*, asserted: DateValue, quoted: DateValue) -> bool:
    """Tell whether the quoted date states every component the asserted date states, with the same value."""
    return all(
        wanted is None or wanted == stated
        for wanted, stated in ((asserted.year, quoted.year), (asserted.month, quoted.month), (asserted.day, quoted.day))
    )


def _with_sign(*, candidates: tuple[Decimal | str, ...] | None, negative: bool) -> tuple[Decimal | str, ...] | None:
    """Apply a leading minus sign. An identifier keeps its digits, so a sign does not apply to it."""
    if candidates is None or not negative:
        return candidates
    return tuple(value.copy_negate() if isinstance(value, Decimal) else value for value in candidates)


def _number_candidates(*, body: str) -> tuple[Decimal | str, ...] | None:
    """Return the plausible values of a number, or None when its notation is not supported."""
    if body.isdigit():
        return (body,) if len(body) > 1 and body.startswith("0") else (Decimal(body),)
    separators = re.findall(r"[.,]", body)
    parts = re.split(r"[.,]", body)
    if len(set(separators)) == 1:
        if len(separators) == 1:
            decimal = Decimal(f"{parts[0]}.{parts[1]}")
            return (decimal, Decimal("".join(parts))) if _is_grouped(groups=parts) else (decimal,)
        return (Decimal("".join(parts)),) if _is_grouped(groups=parts) else None
    decimal_separator = separators[-1]
    if separators.count(decimal_separator) != 1:
        return None
    integer, fraction = body.rsplit(decimal_separator, 1)
    groups = integer.split("," if decimal_separator == "." else ".")
    if not _is_grouped(groups=groups):
        return None
    return (Decimal(f"{''.join(groups)}.{fraction}"),)


def _is_grouped(*, groups: Sequence[str]) -> bool:
    """Tell whether digit groups form one grouped number: the last group has three digits, the middle groups all two or all three."""
    first, *rest = groups
    if not 1 <= len(first) <= 3 or first.startswith("0") or not rest or len(rest[-1]) != 3:
        return False
    middle_lengths = {len(group) for group in rest[:-1]}
    return middle_lengths <= {2} or middle_lengths <= {3}


def _unit_near(*, text: str, start: int, end: int) -> Unit | None:
    """Return the currency or unit written right before or after a number."""
    after = _SUFFIX_UNIT.match(text, end)
    if after and after.group("percent"):
        return Unit(kind=_PERCENT, token=_PERCENT_SIGN)
    before = _PREFIX_UNIT.search(text[:start])
    if before and (before.group("symbol") or _is_currency(word=before.group("code"))):
        return Unit(kind=_CURRENCY, token=(before.group("symbol") or before.group("code")).lower())
    if before and before.group("code").lower() in _UNITS:
        return Unit(kind=_MEASURE, token=before.group("code").lower())
    word = after.group("word") if after else ""
    if _is_currency(word=word):
        return Unit(kind=_CURRENCY, token=word.lower())
    return Unit(kind=_MEASURE, token=word.lower()) if word else None


def _is_currency(*, word: str) -> bool:
    """Tell whether a word written like a currency code is one, so that "VAT 10" is no amount of money."""
    return word == "Rs" or word in _CURRENCY_CODES


def _date_candidates(*, groups: dict[str, str | None]) -> tuple[DateValue, ...]:
    """Return the valid readings of a matched date; the order of day and month can be ambiguous in numeric dates."""
    if groups.get("unsupported"):
        return ()
    if groups.get("month"):
        year = int(str(groups["year"])) if groups.get("year") else None
        day = int(str(groups["day"])) if groups.get("day") else None
        values = [DateValue(year, _MONTHS[str(groups["month"]).lower()], day)]
    elif groups.get("iso_month"):
        values = [DateValue(int(str(groups["iso_year"])), int(str(groups["iso_month"])), int(str(groups["iso_day"])))]
    else:
        year, first, second = int(str(groups["year"])), int(str(groups["first"])), int(str(groups["second"]))
        values = [DateValue(year, second, first), DateValue(year, first, second)]
    return tuple(dict.fromkeys(value for value in values if _is_valid(date=value)))


def _is_valid(*, date: DateValue) -> bool:
    """Tell whether a date exists in the calendar. A date without a year may be a leap day."""
    if date.month is None or not 1 <= date.month <= 12:
        return False
    if date.day is None:
        return True
    return 1 <= date.day <= calendar.monthrange(date.year or 2024, date.month)[1]
