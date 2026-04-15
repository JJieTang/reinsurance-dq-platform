from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from src.contracts import DatasetContract
from src.dq import DQResult
from src.metastore import Metastore
from src.pipeline import (
    DEMO_START_DATE,
    business_date_to_day_number,
    build_schema_drift_result,
    calculate_pass_rate,
    dataset_file_path,
    persist_dataset_run,
    resolve_required_dataset_ids,
    resolve_selected_dataset_ids,
    run_pipeline,
)


def make_contract(dataset_id: str, references_dataset: str | None = None) -> DatasetContract:
    rules: list[dict[str, object]] = [
        {
            "id": f"schema_contract.{dataset_id}",
            "type": "schema_contract",
            "severity": "critical",
            "owner": "governance",
            "description": f"{dataset_id} schema must match.",
            "slo": {"target_pass_rate": 1.0, "window_days": 30},
        }
    ]
    if references_dataset is not None:
        rules.append(
            {
                "id": f"referential.{dataset_id}",
                "type": "referential_integrity",
                "column": "foreign_id",
                "references": {
                    "dataset": references_dataset,
                    "column": "id",
                },
                "severity": "critical",
                "owner": "governance",
                "description": f"{dataset_id} must reference {references_dataset}.",
                "slo": {"target_pass_rate": 1.0, "window_days": 30},
            }
        )

    return DatasetContract.model_validate(
        {
            "dataset": {
                "id": dataset_id,
                "name": dataset_id.title(),
                "domain": "claims",
                "tier": 1,
                "sensitivity": "internal",
                "owner_team": "governance",
                "business_owner": "owner@example.com",
                "data_steward": "steward@example.com",
                "sla_freshness_hours": 24,
                "description": f"{dataset_id} dataset for runner tests.",
            },
            "schema_contract": [
                {"name": "id", "dtype": "string", "required": True},
                {"name": "foreign_id", "dtype": "string", "required": False},
            ],
            "rules": rules,
        }
    )


def test_business_date_to_day_number_uses_demo_anchor() -> None:
    assert business_date_to_day_number(DEMO_START_DATE) == 1
    assert business_date_to_day_number(date(2025, 1, 4)) == 4


def test_business_date_to_day_number_rejects_dates_before_demo() -> None:
    with pytest.raises(ValueError, match="before demo start"):
        business_date_to_day_number(date(2024, 12, 31))


def test_resolve_selected_dataset_ids_preserves_order_and_deduplicates() -> None:
    contracts_by_id = {
        "claims": make_contract("claims"),
        "contracts": make_contract("contracts"),
        "cedents": make_contract("cedents"),
    }

    selected_ids = resolve_selected_dataset_ids(
        ["claims", "contracts", "claims"],
        contracts_by_id,
    )

    assert selected_ids == ["claims", "contracts"]


def test_resolve_required_dataset_ids_adds_reference_dependencies() -> None:
    contracts_by_id = {
        "claims": make_contract("claims", references_dataset="contracts"),
        "contracts": make_contract("contracts", references_dataset="cedents"),
        "cedents": make_contract("cedents"),
    }

    required_ids = resolve_required_dataset_ids(["claims"], contracts_by_id)

    assert required_ids == ["claims", "contracts", "cedents"]


def test_calculate_pass_rate_uses_fraction_of_passed_checks() -> None:
    results = [
        DQResult(
            rule_id="rule.a",
            rule_name="A",
            rule_type="completeness",
            severity="warning",
            column_ref="col_a",
            passed=True,
            records_checked=10,
            records_failed=0,
            failure_rate=0.0,
            threshold="<= 0",
            details="ok",
            checked_at=datetime.now(timezone.utc),
            business_date=date(2025, 1, 1),
        ),
        DQResult(
            rule_id="rule.b",
            rule_name="B",
            rule_type="regex",
            severity="warning",
            column_ref="col_b",
            passed=False,
            records_checked=10,
            records_failed=2,
            failure_rate=0.2,
            threshold="match",
            details="bad",
            checked_at=datetime.now(timezone.utc),
            business_date=date(2025, 1, 1),
        ),
    ]

    assert calculate_pass_rate(results) == 0.5


def test_persist_dataset_run_writes_run_summary_and_checks(tmp_path: Path) -> None:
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
            "glossary_coverage": 1.0,
        }
    )
    run_id = store.start_run("claims", date(2025, 1, 1))
    check_result = DQResult(
        rule_id="completeness.claim_id",
        rule_name="Claim id completeness",
        rule_type="completeness",
        severity="critical",
        column_ref="claim_id",
        passed=True,
        records_checked=10,
        records_failed=0,
        failure_rate=0.0,
        threshold="null rate <= 0",
        details="all claim ids were populated",
        checked_at=datetime.now(timezone.utc),
        business_date=date(2025, 1, 1),
    )

    persist_dataset_run(
        store=store,
        dataset_id="claims",
        run_id=run_id,
        business_date=date(2025, 1, 1),
        data_path=Path("data/raw/day_1/claims.csv"),
        schema_hash="abc123",
        row_count=10,
        pass_rate=1.0,
        check_results=[check_result],
        profile={
            "columns": [
                {
                    "column_name": "claim_id",
                    "ordinal_position": 1,
                    "data_type": "string",
                    "null_rate": 0.0,
                    "distinct_count": 10,
                    "sample_values": ["CLM0001", "CLM0002"],
                    "pii_flag": False,
                }
            ]
        },
    )

    run_row = store.connect().execute(
        """
        SELECT status, row_count, schema_hash, pass_rate
        FROM runs
        WHERE run_id = ?
        """,
        [run_id],
    ).fetchone()
    check_row = store.connect().execute(
        """
        SELECT dataset_id, rule_id, passed
        FROM checks
        WHERE run_id = ?
        """,
        [run_id],
    ).fetchone()
    dataset_row = store.connect().execute(
        """
        SELECT source_path, current_schema_hash, certification
        FROM datasets
        WHERE dataset_id = 'claims'
        """
    ).fetchone()
    column_row = store.connect().execute(
        """
        SELECT last_profiled_run_id, null_rate, distinct_count, sample_values, pii_flag
        FROM columns
        WHERE dataset_id = 'claims' AND column_name = 'claim_id'
        """
    ).fetchone()

    assert run_row == ("succeeded", 10, "abc123", 1.0)
    assert check_row == ("claims", "completeness.claim_id", True)
    assert dataset_row == ("data/raw/day_1/claims.csv", "abc123", "gold")
    assert column_row == (run_id, 0.0, 10, '["CLM0001", "CLM0002"]', False)


def test_build_schema_drift_result_marks_run_as_failed_check() -> None:
    result = build_schema_drift_result(
        business_date=date(2025, 1, 6),
        previous_schema_hash="old123",
        current_schema_hash="new456",
    )

    assert result.rule_id == "system.schema_drift"
    assert result.passed is False
    assert "old123" in result.details
    assert "new456" in result.details


def test_run_pipeline_records_failed_run_when_dataset_file_is_missing(tmp_path: Path) -> None:
    store = Metastore(tmp_path / "metastore.duckdb")
    artifacts = run_pipeline(
        business_date=date(2025, 1, 11),
        dataset_ids=["claims"],
        spark=object(),
        store=store,
        contracts=[make_contract("claims")],
    )

    assert len(artifacts.datasets) == 1
    artifact = artifacts.datasets[0]
    assert artifact.status == "failed"
    assert artifact.dataframe is None
    assert artifact.row_count is None
    assert artifact.pass_rate is None
    assert artifact.error_message is not None
    assert str(dataset_file_path("claims", date(2025, 1, 11))) in artifact.error_message

    run_row = store.connect().execute(
        """
        SELECT status, error_message
        FROM runs
        WHERE run_id = ?
        """,
        [artifact.run_id],
    ).fetchone()
    assert run_row is not None
    assert run_row[0] == "failed"
    assert str(dataset_file_path("claims", date(2025, 1, 11))) in run_row[1]
