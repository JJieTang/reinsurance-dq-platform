from __future__ import annotations

from datetime import date, timedelta
from typing import Any

CERTIFICATION_COLORS = {
    "gold": "#896400",
    "silver": "#4f6375",
    "bronze": "#925b2d",
    "uncertified": "#943c3c",
    "deprecated": "#6a3ca0",
}


def compute_30d_slo(runs: list[dict[str, Any]]) -> float | None:
    """Average successful pass rates in the latest 30-day business-date window."""
    eligible_runs = [
        run for run in runs if run["status"] == "succeeded" and run["pass_rate"] is not None
    ]
    if not eligible_runs:
        return None

    latest_business_date = max(
        date.fromisoformat(str(run["business_date"])) for run in eligible_runs
    )
    cutoff_date = latest_business_date - timedelta(days=29)
    pass_rates = [
        float(run["pass_rate"])
        for run in eligible_runs
        if date.fromisoformat(str(run["business_date"])) >= cutoff_date
    ]
    if not pass_rates:
        return None
    return sum(pass_rates) / len(pass_rates)
