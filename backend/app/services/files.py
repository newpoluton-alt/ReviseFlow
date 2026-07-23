from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.exceptions import ServiceError

CellValue = str | int | float | bool | None


@dataclass(frozen=True)
class DataTable:
    columns: list[str]
    rows: list[dict[str, CellValue]]


def detect_format(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix in {".xlsx", ".xlsm"}:
        return "xlsx"
    if suffix == ".xls":
        raise ServiceError(
            "Legacy .xls files are not supported; save the workbook as .xlsx",
            status_code=415,
            code="unsupported_file_type",
        )
    raise ServiceError(
        "Only CSV and XLSX files are supported",
        status_code=415,
        code="unsupported_file_type",
    )


def parse_table(content: bytes, file_format: str) -> DataTable:
    if file_format == "csv":
        return _parse_csv(content)
    if file_format == "xlsx":
        return _parse_xlsx(content)
    raise ServiceError("Unsupported file format", status_code=415, code="unsupported_file_type")


def _validate_columns(raw_columns: list[Any]) -> list[str]:
    columns = [str(value).strip() if value is not None else "" for value in raw_columns]
    if not columns or all(not column for column in columns):
        raise ServiceError("The file must contain a header row")
    if any(not column for column in columns):
        raise ServiceError("Every column must have a non-empty name")
    if len(columns) != len(set(columns)):
        raise ServiceError("Column names must be unique")
    return columns


def _parse_csv(content: bytes) -> DataTable:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ServiceError("CSV files must use UTF-8 encoding") from exc

    if "\x00" in text:
        raise ServiceError("CSV contains invalid null bytes")

    stream = io.StringIO(text, newline="")
    try:
        sample = text[:8192]
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|") if sample else csv.excel
    except csv.Error:
        dialect = csv.excel

    try:
        reader = csv.reader(stream, dialect)
        raw_header = next(reader)
    except StopIteration as exc:
        raise ServiceError("The uploaded CSV is empty") from exc
    except csv.Error as exc:
        raise ServiceError(f"Could not parse CSV: {exc}") from exc

    columns = _validate_columns(raw_header)
    rows: list[dict[str, CellValue]] = []
    for row_number, values in enumerate(reader, start=2):
        if not values or all(value == "" for value in values):
            continue
        if len(values) != len(columns):
            raise ServiceError(
                f"CSV row {row_number} has {len(values)} values; expected {len(columns)}"
            )
        rows.append(dict(zip(columns, values, strict=True)))
    return DataTable(columns=columns, rows=rows)


def _parse_xlsx(content: bytes) -> DataTable:
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise ServiceError("Could not read the XLSX workbook") from exc
    try:
        worksheet = workbook.active
        iterator = worksheet.iter_rows(values_only=True)
        try:
            raw_header = list(next(iterator))
        except StopIteration as exc:
            raise ServiceError("The uploaded workbook is empty") from exc
        columns = _validate_columns(raw_header)
        rows: list[dict[str, CellValue]] = []
        for values in iterator:
            values_list = list(values[: len(columns)])
            if len(values_list) < len(columns):
                values_list.extend([None] * (len(columns) - len(values_list)))
            if all(value is None for value in values_list):
                continue
            normalized = [_json_cell_value(value) for value in values_list]
            rows.append(dict(zip(columns, normalized, strict=True)))
        return DataTable(columns=columns, rows=rows)
    finally:
        workbook.close()


def _json_cell_value(value: Any) -> CellValue:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return None if not math.isfinite(value) else value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return str(value)


def table_to_csv(table: DataTable) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=table.columns, extrasaction="ignore")
    writer.writeheader()
    for row in table.rows:
        writer.writerow({column: _csv_cell(row.get(column)) for column in table.columns})
    return output.getvalue().encode("utf-8")


def _csv_cell(value: CellValue) -> str | int | float:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value
