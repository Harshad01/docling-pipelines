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

PASSED = "passed"
NOT_IN_QUOTE = "value_not_in_quote"
UNCHECKABLE = "value_uncheckable"

KIND_NUMBER = "number"
KIND_DATE = "date"

_CURRENCY = "currency"
_PERCENT_SIGN = "%"
_PERCENT = "percent"
_MEASURE = "measure"

# shortcut: English month names only. A day, one other word and a year is an unsupported date and is never checked
# by its digits; upgrade by adding the month names of the languages in use.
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
_NUMBER = re.compile(r"(?<!\w)(?P<sign>[-+])?(?P<body>\d+(?:[.,]\d+)*)", re.ASCII)
_PREFIX_UNIT = re.compile(r"(?:(?P<symbol>[$€£¥₹])|(?P<code>[A-Z]{3}|Rs)\.?) ?$")
_SUFFIX_UNIT = re.compile(
    r"(?:/-)?(?P<percent>%)|(?P<attached>[A-Za-z]{1,3})(?![A-Za-z])|(?P<spaced> [A-Za-z]{1,3})(?![A-Za-z])"
)
_SCALE = re.compile(r"(?:[KMBkmb]|bn|mn)(?![A-Za-z])|\s(?:thousand|million|billion|trillion|lakhs?|crores?)\b", re.I)
_SENTENCE_END = re.compile(r"[.!?;](?:\s|$)|\n")
_CURRENCY_SYMBOLS = "$€£¥₹"


@dataclass(frozen=True)
class Unit:
    """A currency or unit written next to a number."""

    kind: str
    token: str
    attached: bool


@dataclass(frozen=True)
class NumberToken:
    """A number found in a text. `candidates` is None when the notation is not supported."""

    raw: str
    candidates: tuple[Decimal | str, ...] | None
    unit: Unit | None
    scaled: bool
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
    quote_numbers = find_numbers(text=quote)
    quote_dates = find_dates(text=quote)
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
            result = _check_number(number=number, quote=quote, quote_numbers=quote_numbers)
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
                start=start,
                end=end,
            )
        )
    return tokens


def find_dates(*, text: str) -> list[DateToken]:
    """Find the dates of a text. A span matched by an earlier pattern is not matched again."""
    found: list[DateToken] = []
    for pattern in _DATE_PATTERNS:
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


def _check_number(*, number: NumberToken, quote: str, quote_numbers: Sequence[NumberToken]) -> str:
    """Compare one asserted number with the numbers of the quote. A scaled quoted number ("5 million") matches no plain one."""
    if number.candidates is None or number.scaled:
        return UNCHECKABLE
    matches = [
        quoted
        for quoted in quote_numbers
        if quoted.candidates
        and not quoted.scaled
        and any(own == other for own in number.candidates for other in quoted.candidates)
    ]
    if not matches:
        return (
            UNCHECKABLE if any(quoted.scaled or quoted.candidates is None for quoted in quote_numbers) else NOT_IN_QUOTE
        )
    return _check_unit(unit=number.unit, matches=matches, quote=quote)


def _check_unit(*, unit: Unit | None, matches: Sequence[NumberToken], quote: str) -> str:
    """Compare the currency or unit of an asserted number with the units beside its matching quoted numbers."""
    if unit is None:
        return PASSED
    quoted_units = [quoted.unit for quoted in matches if quoted.unit is not None and quoted.unit.kind == unit.kind]
    if any(quoted.token == unit.token for quoted in quoted_units):
        return PASSED
    if quoted_units:
        return NOT_IN_QUOTE
    # A spaced word after a number ("12 in total") passes only if it follows a matching number in the same sentence.
    if (
        unit.kind == _MEASURE
        and not unit.attached
        and any(unit.token in _words_after(quote=quote, number=m) for m in matches)
    ):
        return PASSED
    return UNCHECKABLE


def _words_after(*, quote: str, number: NumberToken) -> set[str]:
    """Return the words that follow a number up to the end of its sentence."""
    sentence = _SENTENCE_END.split(quote[number.end :], maxsplit=1)[0]
    return {word.casefold() for word in re.findall(r"\w+", sentence)}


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
    before = _PREFIX_UNIT.search(text[:start])
    if before:
        return Unit(kind=_CURRENCY, token=(before.group("symbol") or before.group("code")).lower(), attached=True)
    after = _SUFFIX_UNIT.match(text, end)
    if after is None:
        return None
    if after.group("percent"):
        return Unit(kind=_PERCENT, token=_PERCENT_SIGN, attached=True)
    word = (after.group("attached") or after.group("spaced")).strip()
    kind = _CURRENCY if word == "Rs" or (len(word) == 3 and word.isupper()) else _MEASURE
    return Unit(kind=kind, token=word.lower(), attached=after.group("attached") is not None)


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
