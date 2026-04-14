from __future__ import annotations

from datetime import date

from pyspark.sql import DataFrame


def profile_dataset(df: DataFrame, business_date: date) -> dict[str, object]:
    """Placeholder profiler until Day 5 wires column stats into the catalog."""
    del df
    return {
        "business_date": business_date.isoformat(),
        "status": "stub",
        "details": "Dataset profiling will be implemented in Day 5.",
    }
