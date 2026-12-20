# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Docling conversion confidence: the `docling_confidence` column type and its mapping.

Docling reports a confidence per document and per page, from the library
(`ConversionResult.confidence`) and from docling-serve (`confidence` in the convert response).
Missing or NaN scores become `None`; they are never stored as `0`.
"""

import math
from typing import Any

import pyarrow as pa

from docpipe.core.constants.constants import Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

POOR_GRADE = "poor"

_INT32_MIN = -(2**31)
_INT32_MAX = 2**31 - 1
_SCORE_FIELDS = ("mean_score", "low_score", "parse_score", "layout_score", "table_score", "ocr_score")
_GRADE_FIELDS = ("mean_grade", "low_grade")

_PAGE_CONFIDENCE_TYPE = pa.struct(
    [
        pa.field("page_no", pa.int32()),
        *(pa.field(name, pa.string()) for name in _GRADE_FIELDS),
        *(pa.field(name, pa.float64()) for name in _SCORE_FIELDS),
    ]
)

DOCLING_CONFIDENCE_TYPE = pa.struct(
    [
        *(pa.field(name, pa.string()) for name in _GRADE_FIELDS),
        *(pa.field(name, pa.float64()) for name in _SCORE_FIELDS),
        pa.field("pages", pa.list_(_PAGE_CONFIDENCE_TYPE)),
    ]
)


def _clean_score(*, value: Any) -> float | None:
    """Return the score as a float, or None when it is absent, NaN, infinite or not a number.

    The confidence is optional metadata, so a value that cannot be used must not fail a good conversion.
    """
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return score if math.isfinite(score) else None


def _parse_page_no(*, key: Any) -> int | None:
    """Return a page key as an int32 value, or None when it cannot fit in Arrow's int32 column."""
    try:
        page_no = int(key)
    except (TypeError, ValueError, OverflowError):
        return None
    return page_no if _INT32_MIN <= page_no <= _INT32_MAX else None


def _grade_name(*, grade: Any) -> str | None:
    """Return a Docling grade as its string value (`poor`, `fair`, `good`, `excellent`, `unspecified`)."""
    return None if grade is None else str(getattr(grade, "value", grade))


def _map_scores(*, scores: dict[str, Any]) -> dict[str, Any]:
    """Pick the grade and score fields shared by a document and a page."""
    if not isinstance(scores, dict):
        scores = {}
    return {
        **{name: _grade_name(grade=scores.get(name)) for name in _GRADE_FIELDS},
        **{name: _clean_score(value=scores.get(name)) for name in _SCORE_FIELDS},
    }


def from_library_report(*, report: Any, log_extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Map a Docling `ConfidenceReport` to the `docling_confidence` value, or None without a report."""
    if report is None:
        return None

    def as_dict(item: Any) -> dict[str, Any]:
        return {name: getattr(item, name, None) for name in (*_GRADE_FIELDS, *_SCORE_FIELDS)}

    page_map = getattr(report, "pages", None)
    pages = []
    for key, page in page_map.items() if isinstance(page_map, dict) else ():
        page_no = _parse_page_no(key=key)
        if page_no is None:
            logger.warning(
                "Skipping Docling confidence for page key %r: not an int32 page number",
                key,
                extra=log_extra,
            )
            continue
        pages.append({"page_no": page_no, **_map_scores(scores=as_dict(page))})
    pages.sort(key=lambda page: page["page_no"])
    return {**_map_scores(scores=as_dict(report)), "pages": pages}


def from_serve_response(
    *, confidence: dict[str, Any] | None, log_extra: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """Map the `confidence` object of a docling-serve response to the `docling_confidence` value.

    Page keys arrive as JSON strings ("1", "2"). An older server sends no `pages` map, which gives
    an empty `pages` list; a page key that is not an int32 integer is skipped with a warning.
    """
    if not confidence or not isinstance(confidence, dict):
        return None
    page_map = confidence.get("pages")
    pages = []
    for key, page in page_map.items() if isinstance(page_map, dict) else ():
        page_no = _parse_page_no(key=key)
        if page_no is None:
            logger.warning(
                "Skipping docling-serve confidence for page key %r: not an int32 page number",
                key,
                extra=log_extra,
            )
            continue
        pages.append({"page_no": page_no, **_map_scores(scores=page)})
    pages.sort(key=lambda page: page["page_no"])
    return {**_map_scores(scores=confidence), "pages": pages}


def set_confidence_column(*, table: pa.Table, values: list[dict[str, Any] | None]) -> pa.Table:
    """Attach `docling_confidence` with its explicit Arrow type, replacing all existing columns of that name."""
    name = OperatorConstants.Columns.DOCLING_CONFIDENCE
    if name in table.column_names:
        # Remove by position because duplicate legacy names make get_field_index return -1.
        table = table.select([idx for idx, col in enumerate(table.column_names) if col != name])
    return table.append_column(pa.field(name, DOCLING_CONFIDENCE_TYPE), pa.array(values, type=DOCLING_CONFIDENCE_TYPE))


def record_low_quality_document(
    *, metadata: dict[str, Any], doc_id: str, doc_name: str, confidence: dict[str, Any] | None
) -> None:
    """Count the document in `low_quality_docs` and list it when Docling grades it `poor`.

    Nothing is skipped or failed; the count is a hint that the input was hard to convert.
    """
    if not confidence or confidence.get("low_grade") != POOR_GRADE:
        return
    metadata[Metrics.External.LOW_QUALITY_DOCS] = metadata.get(Metrics.External.LOW_QUALITY_DOCS, 0) + 1
    metadata.setdefault(Metrics.External.LOW_QUALITY_DOCUMENTS, []).append(
        {"doc_id": doc_id, "doc_name": doc_name, "low_grade": confidence["low_grade"]}
    )
