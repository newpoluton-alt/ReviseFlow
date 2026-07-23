from __future__ import annotations

import pandas as pd
import pandera.pandas as pa

from app.exceptions import ServiceError
from app.services.files import DataTable


def validate_table_shape(table: DataTable) -> None:
    """Use Pandera to enforce the parsed table contract before analysis."""

    frame = pd.DataFrame(table.rows, columns=table.columns)
    schema = pa.DataFrameSchema(
        {column: pa.Column(dtype=None, nullable=True, required=True) for column in table.columns},
        strict=True,
        ordered=True,
        coerce=False,
    )
    try:
        schema.validate(frame, lazy=True)
    except pa.errors.SchemaErrors as exc:
        raise ServiceError(
            "The uploaded table failed structural validation",
            code="schema_validation_failed",
        ) from exc
