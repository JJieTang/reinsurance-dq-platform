from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from src.dq import DQResult
from src.incidents import IncidentManager
from src.metastore import Metastore


def build_result(
    *,
    passed: bool,
    business_date: date,
    details: str,
) -> DQResult:
    return DQResult(
        rule_id="completeness.loss_ratio",
        rule_name="Loss ratio completeness",
        rule_type="completeness",
        severity="warning",
        column_ref="loss_ratio",
        passed=passed,
        records_checked=100,
        records_failed=0 if passed else 6,
        failure_rate=0.0 if passed else 0.06,
        threshold="null rate <= 0.0",
        details=details,
        checked_at=datetime.now(timezone.utc),
        business_date=business_date,
    )


def build_store(tmp_path: Path) -> Metastore:
    store = Metastore(tmp_path / "metastore.duckdb")
    store.bootstrap()
    store.upsert_dataset(
        {
            "dataset_id": "claims",
            "dataset_name": "Claims",
            "domain": "claims",
            "tier": 1,
            "sensitivity": "confidential",
            "owner_team": "claims-analytics",
            "business_owner": "owner@example.com",
            "data_steward": "steward@example.com",
            "sla_freshness_hours": 24,
            "description": "Claims dataset",
        }
    )
    return store


def fetch_incidents(store: Metastore) -> list[tuple]:
    return store.connect().execute(
        """
        SELECT incident_id,
               status,
               first_seen_run_id,
               last_seen_run_id,
               opened_at,
               last_seen_date,
               resolved_at,
               assigned_team,
               description
        FROM incidents
        ORDER BY opened_at, incident_id
        """
    ).fetchall()


def test_first_failure_opens_incident(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    manager = IncidentManager(store)

    manager.reconcile(
        run_id="run-1",
        dataset_id="claims",
        business_date=date(2025, 1, 4),
        check_results=[
            build_result(
                passed=False,
                business_date=date(2025, 1, 4),
                details="loss_ratio null rate breached",
            )
        ],
    )

    incidents = fetch_incidents(store)

    assert len(incidents) == 1
    assert incidents[0][1] == "open"
    assert incidents[0][2] == "run-1"
    assert incidents[0][3] == "run-1"
    assert incidents[0][4] == date(2025, 1, 4)
    assert incidents[0][5] == date(2025, 1, 4)
    assert incidents[0][6] is None
    assert incidents[0][7] == "claims-analytics"
    assert incidents[0][8] == "loss_ratio null rate breached"


def test_second_consecutive_failure_updates_existing_incident(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    manager = IncidentManager(store)

    manager.reconcile(
        run_id="run-1",
        dataset_id="claims",
        business_date=date(2025, 1, 4),
        check_results=[
            build_result(
                passed=False,
                business_date=date(2025, 1, 4),
                details="first failure",
            )
        ],
    )
    first_incident_id = fetch_incidents(store)[0][0]

    manager.reconcile(
        run_id="run-2",
        dataset_id="claims",
        business_date=date(2025, 1, 5),
        check_results=[
            build_result(
                passed=False,
                business_date=date(2025, 1, 5),
                details="second failure",
            )
        ],
    )

    incidents = fetch_incidents(store)

    assert len(incidents) == 1
    assert incidents[0][0] == first_incident_id
    assert incidents[0][1] == "open"
    assert incidents[0][2] == "run-1"
    assert incidents[0][3] == "run-2"
    assert incidents[0][4] == date(2025, 1, 4)
    assert incidents[0][5] == date(2025, 1, 5)
    assert incidents[0][6] is None
    assert incidents[0][8] == "second failure"


def test_success_after_failure_auto_resolves_incident(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    manager = IncidentManager(store)

    manager.reconcile(
        run_id="run-1",
        dataset_id="claims",
        business_date=date(2025, 1, 4),
        check_results=[
            build_result(
                passed=False,
                business_date=date(2025, 1, 4),
                details="failure to resolve later",
            )
        ],
    )

    manager.reconcile(
        run_id="run-2",
        dataset_id="claims",
        business_date=date(2025, 1, 6),
        check_results=[
            build_result(
                passed=True,
                business_date=date(2025, 1, 6),
                details="recovered",
            )
        ],
    )

    incidents = fetch_incidents(store)

    assert len(incidents) == 1
    assert incidents[0][1] == "resolved"
    assert incidents[0][2] == "run-1"
    assert incidents[0][3] == "run-1"
    assert incidents[0][4] == date(2025, 1, 4)
    assert incidents[0][5] == date(2025, 1, 4)
    assert incidents[0][6] == date(2025, 1, 6)


def test_new_failure_after_resolution_creates_new_incident(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    manager = IncidentManager(store)

    manager.reconcile(
        run_id="run-1",
        dataset_id="claims",
        business_date=date(2025, 1, 4),
        check_results=[
            build_result(
                passed=False,
                business_date=date(2025, 1, 4),
                details="first failure",
            )
        ],
    )
    first_incident_id = fetch_incidents(store)[0][0]

    manager.reconcile(
        run_id="run-2",
        dataset_id="claims",
        business_date=date(2025, 1, 5),
        check_results=[
            build_result(
                passed=True,
                business_date=date(2025, 1, 5),
                details="recovered",
            )
        ],
    )

    manager.reconcile(
        run_id="run-3",
        dataset_id="claims",
        business_date=date(2025, 1, 7),
        check_results=[
            build_result(
                passed=False,
                business_date=date(2025, 1, 7),
                details="new failure after resolve",
            )
        ],
    )

    incidents = fetch_incidents(store)

    assert len(incidents) == 2
    assert incidents[0][0] == first_incident_id
    assert incidents[0][1] == "resolved"
    assert incidents[0][6] == date(2025, 1, 5)

    assert incidents[1][0] != first_incident_id
    assert incidents[1][1] == "open"
    assert incidents[1][2] == "run-3"
    assert incidents[1][3] == "run-3"
    assert incidents[1][4] == date(2025, 1, 7)
    assert incidents[1][5] == date(2025, 1, 7)
    assert incidents[1][6] is None
