from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timezone, timedelta

from src.metastore import Metastore


@dataclass(frozen=True, slots=True)
class CertificationSignals:
    """Binary governance signals used to grade one dataset."""

    has_owner: bool
    glossary_coverage_ok: bool
    slo_30d_ok: bool
    freshness_ok: bool
    tier: int

    @property
    def passed_signal_count(self) -> int:
        """Count the non-tier signals that are currently healthy."""
        return sum(
            [
                self.has_owner,
                self.glossary_coverage_ok,
                self.slo_30d_ok,
                self.freshness_ok,
            ]
        )


def compute_certification(
    dataset_id: str,
    store: Metastore,
    as_of_date: date,
) -> str:
    """Compute a certification label from ownership, metadata, quality, freshness, and tier."""
    dataset = store.get_dataset_record(dataset_id)
    if dataset is None:
        raise ValueError(f"Unknown dataset id: {dataset_id}")

    signals = compute_certification_signals(
        dataset_id=dataset_id,
        store=store,
        as_of_date=as_of_date,
    )
    certification = _certification_from_signals(signals)
    store.update_dataset_certification(dataset_id, certification)
    return certification


def compute_certification_signals(
    dataset_id: str,
    store: Metastore,
    as_of_date: date,
) -> CertificationSignals:
    """Collect the five Day 5 certification inputs for one dataset."""
    dataset = store.get_dataset_record(dataset_id)
    if dataset is None:
        raise ValueError(f"Unknown dataset id: {dataset_id}")

    owner_team = (dataset.get("owner_team") or "").strip()
    business_owner = (dataset.get("business_owner") or "").strip()
    data_steward = (dataset.get("data_steward") or "").strip()
    glossary_coverage = float(dataset.get("glossary_coverage") or 0.0)
    tier = int(dataset["tier"])

    window_start = as_of_date - timedelta(days=29)
    slo_30d = store.get_average_critical_signal_rate(
        dataset_id=dataset_id,
        start_business_date=window_start,
        end_business_date=as_of_date,
    )
    latest_successful_run_date = store.get_latest_successful_run_date(
        dataset_id=dataset_id,
        as_of_date=as_of_date,
    )

    return CertificationSignals(
        has_owner=bool(owner_team and business_owner and data_steward),
        glossary_coverage_ok=glossary_coverage >= 0.8,
        slo_30d_ok=(slo_30d or 0.0) >= 0.95,
        freshness_ok=_is_fresh_enough(
            latest_successful_run_date=latest_successful_run_date,
            as_of_date=as_of_date,
            sla_freshness_hours=int(dataset["sla_freshness_hours"]),
        ),
        tier=tier,
    )


def _certification_from_signals(signals: CertificationSignals) -> str:
    """Map the signal bundle into the platform's five certification labels."""
    if signals.tier >= 4:
        return "deprecated"

    healthy_signal_count = signals.passed_signal_count
    if healthy_signal_count <= 1:
        return "uncertified"
    if healthy_signal_count == 2:
        return "bronze"
    if healthy_signal_count == 3:
        return "silver" if signals.tier <= 2 else "bronze"
    if signals.tier == 1:
        return "gold"
    if signals.tier == 2:
        return "silver"
    return "bronze"


def _is_fresh_enough(
    latest_successful_run_date: date | None,
    as_of_date: date,
    sla_freshness_hours: int,
) -> bool:
    if latest_successful_run_date is None:
        return False

    latest_timestamp = datetime.combine(
        latest_successful_run_date,
        time.max,
        tzinfo=timezone.utc,
    )
    as_of_timestamp = datetime.combine(
        as_of_date,
        time.max,
        tzinfo=timezone.utc,
    )
    age_hours = (as_of_timestamp - latest_timestamp).total_seconds() / 3600
    return age_hours <= sla_freshness_hours
