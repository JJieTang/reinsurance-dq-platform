from __future__ import annotations

from datetime import date
from pathlib import Path

from src.certification import compute_certification
from src.metastore import Metastore


def seed_dataset(
    store: Metastore,
    *,
    dataset_id: str,
    tier: int,
    owner_team: str = "governance-office",
    business_owner: str = "owner@example.com",
    data_steward: str = "steward@example.com",
    glossary_coverage: float = 1.0,
    sla_freshness_hours: int = 24,
) -> None:
    store.upsert_dataset(
        {
            "dataset_id": dataset_id,
            "dataset_name": dataset_id.title(),
            "domain": "underwriting",
            "tier": tier,
            "sensitivity": "internal",
            "owner_team": owner_team,
            "business_owner": business_owner,
            "data_steward": data_steward,
            "sla_freshness_hours": sla_freshness_hours,
            "description": f"{dataset_id} dataset",
            "glossary_coverage": glossary_coverage,
        }
    )


def add_successful_run(
    store: Metastore,
    *,
    dataset_id: str,
    business_date: date,
    pass_rate: float,
) -> None:
    run_id = store.start_run(dataset_id, business_date)
    store.finish_run(
        run_id=run_id,
        status="succeeded",
        row_count=100,
        pass_rate=pass_rate,
    )


def current_certification(store: Metastore, dataset_id: str) -> str:
    row = store.connect().execute(
        """
        SELECT certification
        FROM datasets
        WHERE dataset_id = ?
        """,
        [dataset_id],
    ).fetchone()
    assert row is not None
    return row[0]


def build_store(tmp_path: Path) -> Metastore:
    store = Metastore(tmp_path / "metastore.duckdb")
    store.bootstrap()
    return store


def test_compute_certification_returns_gold_for_healthy_tier_one_dataset(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    seed_dataset(store, dataset_id="contracts", tier=1, glossary_coverage=1.0)
    add_successful_run(
        store,
        dataset_id="contracts",
        business_date=date(2025, 1, 10),
        pass_rate=0.99,
    )

    certification = compute_certification(
        dataset_id="contracts",
        store=store,
        as_of_date=date(2025, 1, 10),
    )

    assert certification == "gold"
    assert current_certification(store, "contracts") == "gold"


def test_compute_certification_returns_silver_for_healthy_tier_two_dataset(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    seed_dataset(store, dataset_id="claims", tier=2, glossary_coverage=0.95)
    add_successful_run(
        store,
        dataset_id="claims",
        business_date=date(2025, 1, 10),
        pass_rate=0.97,
    )

    certification = compute_certification(
        dataset_id="claims",
        store=store,
        as_of_date=date(2025, 1, 10),
    )

    assert certification == "silver"
    assert current_certification(store, "claims") == "silver"


def test_compute_certification_returns_bronze_for_healthy_tier_three_dataset(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    seed_dataset(store, dataset_id="cedents", tier=3, glossary_coverage=0.9)
    add_successful_run(
        store,
        dataset_id="cedents",
        business_date=date(2025, 1, 10),
        pass_rate=0.96,
    )

    certification = compute_certification(
        dataset_id="cedents",
        store=store,
        as_of_date=date(2025, 1, 10),
    )

    assert certification == "bronze"
    assert current_certification(store, "cedents") == "bronze"


def test_compute_certification_returns_uncertified_when_signals_are_missing(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    seed_dataset(
        store,
        dataset_id="raw_feed",
        tier=1,
        owner_team="",
        glossary_coverage=0.2,
    )

    certification = compute_certification(
        dataset_id="raw_feed",
        store=store,
        as_of_date=date(2025, 1, 10),
    )

    assert certification == "uncertified"
    assert current_certification(store, "raw_feed") == "uncertified"


def test_compute_certification_returns_deprecated_for_high_tier_dataset(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    seed_dataset(store, dataset_id="legacy_extract", tier=4, glossary_coverage=1.0)
    add_successful_run(
        store,
        dataset_id="legacy_extract",
        business_date=date(2025, 1, 10),
        pass_rate=1.0,
    )

    certification = compute_certification(
        dataset_id="legacy_extract",
        store=store,
        as_of_date=date(2025, 1, 10),
    )

    assert certification == "deprecated"
    assert current_certification(store, "legacy_extract") == "deprecated"
