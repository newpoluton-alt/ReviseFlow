from __future__ import annotations

import math
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime
from statistics import median

from dateutil import parser as date_parser

from app.services.files import CellValue, DataTable

NULL_MARKERS = {"", "null", "none", "n/a", "na", "nan", "nil", "-"}
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
NUMERIC_HINTS = {
    "age",
    "amount",
    "balance",
    "count",
    "cost",
    "latitude",
    "longitude",
    "percent",
    "percentage",
    "price",
    "probability",
    "quantity",
    "rate",
    "rating",
    "score",
    "spend",
    "total",
}
NONNEGATIVE_HINTS = {
    "amount",
    "balance",
    "cost",
    "count",
    "price",
    "quantity",
    "spend",
    "total",
}
DATE_HINTS = {"date", "datetime", "dob", "timestamp", "created", "updated", "time"}
BOOLEAN_HINTS = {
    "active",
    "approved",
    "boolean",
    "enabled",
    "flag",
    "has",
    "is",
    "valid",
    "verified",
}
TRUE_MARKERS = {"1", "true", "t", "yes", "y", "on"}
FALSE_MARKERS = {"0", "false", "f", "no", "n", "off"}


@dataclass(frozen=True)
class SuggestedCorrection:
    row_index: int
    column_name: str
    group_key: str
    issue_type: str
    severity: str
    message: str
    original_value: CellValue
    proposed_value: CellValue
    confidence: float


@dataclass(frozen=True)
class ColumnProfile:
    kind: str
    numeric_values: list[float]
    range_min: float | None = None
    range_max: float | None = None
    outlier_low: float | None = None
    outlier_high: float | None = None
    numeric_median: float | None = None


def generate_corrections(table: DataTable) -> list[SuggestedCorrection]:
    profiles = {
        column: _profile_column(column, [row.get(column) for row in table.rows])
        for column in table.columns
    }
    corrections: list[SuggestedCorrection] = []
    for row_index, row in enumerate(table.rows):
        for column in table.columns:
            suggestion = _suggest(row_index, column, row.get(column), profiles[column])
            if suggestion is not None and _values_differ(
                suggestion.proposed_value, suggestion.original_value
            ):
                corrections.append(suggestion)
    return corrections


def _tokens(column: str) -> set[str]:
    return {token for token in re.split(r"[^a-z0-9]+", column.lower()) if token}


def _profile_column(column: str, values: list[CellValue]) -> ColumnProfile:
    tokens = _tokens(column)
    nonblank = [value for value in values if not _is_blank(value)]

    if tokens & DATE_HINTS:
        return ColumnProfile(kind="date", numeric_values=[])

    if "email" in tokens:
        return ColumnProfile(kind="email", numeric_values=[])
    email_matches = sum(
        1
        for value in nonblank
        if isinstance(value, str) and EMAIL_PATTERN.fullmatch(value.strip()) is not None
    )
    if nonblank and email_matches / len(nonblank) >= 0.8:
        return ColumnProfile(kind="email", numeric_values=[])

    parsed_booleans = [_parse_boolean(value) for value in nonblank]
    boolean_matches = [value for value in parsed_booleans if value is not None]
    boolean_hint = bool(tokens & BOOLEAN_HINTS) or column.lower().startswith(("is_", "has_"))
    if boolean_hint and nonblank and len(boolean_matches) / len(nonblank) >= 0.75:
        return ColumnProfile(kind="boolean", numeric_values=[])
    if (
        len(nonblank) >= 2
        and len(boolean_matches) == len(nonblank)
        and len(set(boolean_matches)) == 2
    ):
        return ColumnProfile(kind="boolean", numeric_values=[])

    parsed = [_parse_number(value) for value in nonblank]
    numeric_values = [value for value in parsed if value is not None]
    numeric_hint = bool(tokens & NUMERIC_HINTS)
    if numeric_hint or (len(nonblank) >= 2 and len(numeric_values) / len(nonblank) >= 0.75):
        range_min, range_max = _semantic_range(tokens)
        low, high, center = _outlier_bounds(numeric_values)
        return ColumnProfile(
            kind="numeric",
            numeric_values=numeric_values,
            range_min=range_min,
            range_max=range_max,
            outlier_low=low,
            outlier_high=high,
            numeric_median=center,
        )
    return ColumnProfile(kind="text", numeric_values=[])


def _suggest(
    row_index: int,
    column: str,
    original: CellValue,
    profile: ColumnProfile,
) -> SuggestedCorrection | None:
    if isinstance(original, str) and original.strip().lower() in NULL_MARKERS:
        return SuggestedCorrection(
            row_index,
            column,
            f"blank-normalization:{column}",
            "blank_normalization",
            "warning",
            "Normalize a blank-like marker to null",
            original,
            None,
            1.0,
        )

    if profile.kind == "email" and isinstance(original, str):
        proposed = original.strip().lower()
        if proposed != original:
            return SuggestedCorrection(
                row_index,
                column,
                f"email-normalization:{column}",
                "email_normalization",
                "warning",
                "Trim and lowercase the email address",
                original,
                proposed,
                1.0 if EMAIL_PATTERN.fullmatch(proposed) else 0.8,
            )

    if profile.kind == "boolean":
        proposed_boolean = _parse_boolean(original)
        if proposed_boolean is not None and _values_differ(proposed_boolean, original):
            return SuggestedCorrection(
                row_index,
                column,
                f"boolean-normalization:{column}",
                "boolean_normalization",
                "warning",
                "Normalize the value to a canonical boolean",
                original,
                proposed_boolean,
                0.99,
            )

    if profile.kind == "numeric":
        parsed = _parse_number(original)
        if parsed is not None:
            proposed: CellValue = _canonical_number(parsed)
            issue_type = "numeric_coercion"
            message = "Coerce the value to a canonical number"
            severity = "warning"
            confidence = 0.98
            if profile.range_min is not None and parsed < profile.range_min:
                proposed = _canonical_number(profile.range_min)
                issue_type = "range_violation"
                message = f"Clamp the value to the minimum of {profile.range_min:g}"
                severity = "error"
                confidence = 0.95
            elif profile.range_max is not None and parsed > profile.range_max:
                proposed = _canonical_number(profile.range_max)
                issue_type = "range_violation"
                message = f"Clamp the value to the maximum of {profile.range_max:g}"
                severity = "error"
                confidence = 0.95
            elif (
                len(profile.numeric_values) >= 5
                and profile.outlier_low is not None
                and profile.outlier_high is not None
                and (parsed < profile.outlier_low or parsed > profile.outlier_high)
                and profile.numeric_median is not None
            ):
                proposed = _canonical_number(profile.numeric_median)
                issue_type = "outlier"
                message = "Replace the statistical outlier with the column median"
                severity = "warning"
                confidence = 0.75
            if proposed != original:
                return SuggestedCorrection(
                    row_index,
                    column,
                    f"{issue_type.replace('_', '-')}:{column}",
                    issue_type,
                    severity,
                    message,
                    original,
                    proposed,
                    confidence,
                )

    if profile.kind == "date" and isinstance(original, str):
        date_result = _normalize_date(original)
        if date_result is not None and date_result[0] != original.strip():
            proposed_date, issue_type, message, confidence = date_result
            return SuggestedCorrection(
                row_index,
                column,
                f"date-normalization:{column}",
                issue_type,
                "error" if issue_type == "invalid_date" else "warning",
                message,
                original,
                proposed_date,
                confidence,
            )

    if isinstance(original, str) and original != original.strip():
        return SuggestedCorrection(
            row_index,
            column,
            f"trim-whitespace:{column}",
            "trim_whitespace",
            "warning",
            "Remove leading or trailing whitespace",
            original,
            original.strip(),
            1.0,
        )
    return None


def _is_blank(value: CellValue) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in NULL_MARKERS)


def _parse_number(value: CellValue) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    text = re.sub(r"^[\$€£¥]", "", text)
    text = text.rstrip("%").replace(",", "").replace("_", "").replace(" ", "")
    try:
        numeric = float(text)
    except ValueError:
        return None
    if not math.isfinite(numeric):
        return None
    return -numeric if negative else numeric


def _parse_boolean(value: CellValue) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    if normalized in TRUE_MARKERS:
        return True
    if normalized in FALSE_MARKERS:
        return False
    return None


def _canonical_number(value: float) -> int | float:
    if value.is_integer():
        return int(value)
    return float(f"{value:.12g}")


def _semantic_range(tokens: set[str]) -> tuple[float | None, float | None]:
    if "age" in tokens:
        return 0.0, 120.0
    if tokens & {"percent", "percentage"}:
        return 0.0, 100.0
    if "latitude" in tokens:
        return -90.0, 90.0
    if "longitude" in tokens:
        return -180.0, 180.0
    if "rating" in tokens:
        return 0.0, 5.0
    if tokens & {"probability", "confidence"}:
        return 0.0, 1.0
    if tokens & NONNEGATIVE_HINTS:
        return 0.0, None
    return None, None


def _percentile(sorted_values: list[float], percentile: float) -> float:
    position = (len(sorted_values) - 1) * percentile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction


def _outlier_bounds(values: list[float]) -> tuple[float | None, float | None, float | None]:
    if len(values) < 5:
        return None, None, median(values) if values else None
    ordered = sorted(values)
    q1 = _percentile(ordered, 0.25)
    q3 = _percentile(ordered, 0.75)
    iqr = q3 - q1
    if iqr <= 0:
        return None, None, median(ordered)
    return q1 - 1.5 * iqr, q3 + 1.5 * iqr, median(ordered)


def _normalize_date(value: str) -> tuple[str, str, str, float] | None:
    text = value.strip()
    if (
        not text
        or text.isdigit()
        or re.search(r"(?<!\d)\d{4}(?!\d)", text) is None
    ):
        return None
    try:
        parsed = date_parser.parse(
            text,
            fuzzy=False,
            default=datetime(2000, 1, 1),
        )
    except (ValueError, OverflowError):
        invalid_iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
        if invalid_iso is None:
            return None
        year, month, day = (int(part) for part in invalid_iso.groups())
        if month < 1 or month > 12 or day < 1:
            return None
        last_day = monthrange(year, month)[1]
        if day <= last_day:
            return None
        clamped = date(year, month, last_day).isoformat()
        return (
            clamped,
            "invalid_date",
            f"Clamp the invalid day to the end of {year:04d}-{month:02d}",
            0.9,
        )
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC)
    has_time = any(separator in text for separator in (":", "T")) or isinstance(parsed, datetime)
    if has_time and (parsed.hour or parsed.minute or parsed.second or "T" in text):
        normalized = parsed.isoformat()
    else:
        normalized = date(parsed.year, parsed.month, parsed.day).isoformat()
    return normalized, "date_normalization", "Normalize the date to ISO 8601", 0.95


def _values_differ(left: CellValue, right: CellValue) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is not type(right) or left != right
    return left != right
