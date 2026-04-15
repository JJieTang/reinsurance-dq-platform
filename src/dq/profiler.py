from __future__ import annotations

from datetime import date
import re

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

PII_NAME_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"email",
        r"phone",
        r"mobile",
        r"address",
        r"first_name",
        r"last_name",
        r"full_name",
        r"\bname\b",
    )
)


def profile_dataset(
    df: DataFrame,
    business_date: date,
    row_count: int | None = None,
    sample_limit: int = 5,
) -> dict[str, object]:
    """Compute lightweight column profiling stats for the metastore catalog."""
    total_rows = row_count if row_count is not None else df.count()
    aggregate_expressions = []
    missing_expressions: dict[str, object] = {}

    for field in df.schema.fields:
        missing_expression = _missing_value_expression(df, field.name)
        missing_expressions[field.name] = missing_expression
        aggregate_expressions.append(
            F.sum(F.when(missing_expression, 1).otherwise(0)).alias(f"{field.name}__nulls")
        )
        aggregate_expressions.append(
            F.countDistinct(F.col(field.name)).alias(f"{field.name}__distinct")
        )

    aggregate_row = df.agg(*aggregate_expressions).collect()[0].asDict() if aggregate_expressions else {}
    column_profiles = []

    for position, field in enumerate(df.schema.fields, start=1):
        null_count = int(aggregate_row.get(f"{field.name}__nulls") or 0)
        distinct_count = int(aggregate_row.get(f"{field.name}__distinct") or 0)
        null_rate = 0.0 if total_rows == 0 else null_count / total_rows
        sample_values = [
            _normalize_sample_value(row[field.name])
            for row in (
                df.where(~missing_expressions[field.name])
                .select(field.name)
                .distinct()
                .orderBy(F.col(field.name).cast("string"))
                .limit(sample_limit)
                .collect()
            )
        ]
        column_profiles.append(
            {
                "column_name": field.name,
                "ordinal_position": position,
                "data_type": field.dataType.simpleString(),
                "null_rate": null_rate,
                "distinct_count": distinct_count,
                "sample_values": sample_values,
                "pii_flag": _looks_like_pii(field.name),
            }
        )

    return {
        "business_date": business_date.isoformat(),
        "row_count": total_rows,
        "column_count": len(df.columns),
        "columns": column_profiles,
        "status": "completed",
        "details": _build_profile_details(total_rows=total_rows, column_count=len(column_profiles)),
    }


def _looks_like_pii(column_name: str) -> bool:
    return any(pattern.search(column_name) for pattern in PII_NAME_PATTERNS)


def _missing_value_expression(df: DataFrame, column_name: str) -> object:
    field = df.schema[column_name]
    expression = F.col(column_name).isNull()
    if field.dataType.simpleString() in {"double", "float"}:
        expression = expression | F.isnan(F.col(column_name))
    return expression


def _normalize_sample_value(value: object) -> str:
    if value is None:
        return "null"
    return str(value)


def _build_profile_details(*, total_rows: int, column_count: int) -> str:
    if column_count == 0:
        return "Profiled an empty schema with no columns."
    if total_rows == 0:
        return f"Profiled {column_count} columns from an empty dataset."
    return f"Profiled {column_count} columns across {total_rows} rows."
