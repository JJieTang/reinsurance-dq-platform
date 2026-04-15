from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import pytest
from pyspark.sql import SparkSession
from pyspark.sql.types import (
    DateType,
    DoubleType,
    LongType,
    StringType,
    StructField,
    StructType,
)

from src.contracts import DatasetContract, load_contract
from src.dq import DQEngine
from src.metastore import Metastore


@pytest.fixture(scope="module")
def spark() -> SparkSession:
    os.environ["PYSPARK_PYTHON"] = sys.executable
    os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable
    session = (
        SparkSession.builder.appName("dq-engine-tests")
        .master("local[1]")
        .getOrCreate()
    )
    try:
        yield session
    finally:
        session.stop()


def build_contract_for_rule(
    *,
    schema_contract: list[dict[str, object]],
    rule: dict[str, object],
) -> DatasetContract:
    return DatasetContract.model_validate(
        {
            "dataset": {
                "id": "claims",
                "name": "Claims",
                "domain": "claims",
                "tier": 1,
                "sensitivity": "confidential",
                "owner_team": "claims-analytics",
                "business_owner": "owner@example.com",
                "data_steward": "steward@example.com",
                "sla_freshness_hours": 24,
                "description": "Rule-focused DQ engine test contract.",
            },
            "schema_contract": schema_contract,
            "rules": [rule],
        }
    )


def test_schema_contract_accepts_equivalent_spark_types(spark: SparkSession) -> None:
    contract = load_contract("contracts/claims.contract.yaml")
    schema_rule = next(rule for rule in contract.rules if rule.type == "schema_contract")
    schema = StructType(
        [
            StructField("claim_id", StringType(), False),
            StructField("contract_id", StringType(), False),
            StructField("cedent_id", StringType(), False),
            StructField("source_policy_id", LongType(), False),
            StructField("claim_amount_eur", DoubleType(), False),
            StructField("claim_status", StringType(), False),
            StructField("loss_date", DateType(), False),
            StructField("reported_date", DateType(), False),
            StructField("loss_ratio", DoubleType(), False),
        ]
    )
    df = spark.createDataFrame([], schema=schema)

    result = DQEngine()._check_schema_contract(
        df=df,
        contract=contract,
        rule=schema_rule,
        business_date=date(2025, 1, 1),
        _related_datasets={},
    )

    assert result.passed is True
    assert result.records_failed == 0


def test_run_evaluates_completeness_rule_against_null_rate(spark: SparkSession) -> None:
    contract = build_contract_for_rule(
        schema_contract=[
            {"name": "claim_id", "dtype": "string", "required": True},
            {"name": "loss_ratio", "dtype": "double", "required": False},
        ],
        rule={
            "id": "completeness.loss_ratio",
            "type": "completeness",
            "column": "loss_ratio",
            "max_null_rate": 0.25,
            "severity": "warning",
            "owner": "claims-analytics",
            "description": "Loss ratio should usually be populated.",
            "slo": {"target_pass_rate": 0.95, "window_days": 30},
        },
    )
    df = spark.createDataFrame(
        [
            {"claim_id": "CLM-001", "loss_ratio": 0.12},
            {"claim_id": "CLM-002", "loss_ratio": None},
            {"claim_id": "CLM-003", "loss_ratio": None},
            {"claim_id": "CLM-004", "loss_ratio": 0.33},
        ],
        schema="claim_id string, loss_ratio double",
    )

    results = DQEngine().run(
        df=df,
        contract=contract,
        business_date=date(2025, 1, 1),
    )

    assert len(results) == 1
    result = results[0]
    assert result.rule_id == "completeness.loss_ratio"
    assert result.passed is False
    assert result.records_checked == 4
    assert result.records_failed == 2
    assert result.failure_rate == pytest.approx(0.5)


def test_run_evaluates_uniqueness_rule_using_duplicate_rows(spark: SparkSession) -> None:
    contract = build_contract_for_rule(
        schema_contract=[
            {"name": "claim_id", "dtype": "string", "required": True},
        ],
        rule={
            "id": "uniqueness.claim_id",
            "type": "uniqueness",
            "column": "claim_id",
            "severity": "critical",
            "owner": "claims-analytics",
            "description": "Claim ids must be unique.",
            "slo": {"target_pass_rate": 1.0, "window_days": 30},
        },
    )
    df = spark.createDataFrame(
        [
            {"claim_id": "CLM-001"},
            {"claim_id": "CLM-001"},
            {"claim_id": "CLM-002"},
            {"claim_id": None},
        ],
        schema="claim_id string",
    )

    results = DQEngine().run(
        df=df,
        contract=contract,
        business_date=date(2025, 1, 1),
    )

    assert len(results) == 1
    result = results[0]
    assert result.rule_id == "uniqueness.claim_id"
    assert result.passed is False
    assert result.records_checked == 4
    assert result.records_failed == 2
    assert "duplicate key groups" in result.details


def test_run_evaluates_range_rule_on_non_null_rows_only(spark: SparkSession) -> None:
    contract = build_contract_for_rule(
        schema_contract=[
            {"name": "loss_ratio", "dtype": "double", "required": False},
        ],
        rule={
            "id": "range.loss_ratio",
            "type": "range",
            "column": "loss_ratio",
            "min_value": 0.0,
            "max_value": 1.0,
            "severity": "warning",
            "owner": "claims-analytics",
            "description": "Loss ratio should stay between zero and one.",
            "slo": {"target_pass_rate": 0.95, "window_days": 30},
        },
    )
    df = spark.createDataFrame(
        [
            {"loss_ratio": 0.10},
            {"loss_ratio": 1.20},
            {"loss_ratio": None},
            {"loss_ratio": -0.05},
        ],
        schema="loss_ratio double",
    )

    results = DQEngine().run(
        df=df,
        contract=contract,
        business_date=date(2025, 1, 1),
    )

    assert len(results) == 1
    result = results[0]
    assert result.rule_id == "range.loss_ratio"
    assert result.passed is False
    assert result.records_checked == 3
    assert result.records_failed == 2
    assert result.threshold == "0 <= loss_ratio <= 1"


def test_run_evaluates_referential_integrity_against_related_dataset(
    spark: SparkSession,
) -> None:
    contract = build_contract_for_rule(
        schema_contract=[
            {"name": "claim_id", "dtype": "string", "required": True},
            {"name": "contract_id", "dtype": "string", "required": True},
        ],
        rule={
            "id": "referential.contract_id",
            "type": "referential_integrity",
            "column": "contract_id",
            "references": {
                "dataset": "contracts",
                "column": "contract_id",
            },
            "severity": "critical",
            "owner": "claims-analytics",
            "description": "Every claim must point at a known contract.",
            "slo": {"target_pass_rate": 1.0, "window_days": 30},
        },
    )
    claims_df = spark.createDataFrame(
        [
            {"claim_id": "CLM-001", "contract_id": "CTR-001"},
            {"claim_id": "CLM-002", "contract_id": "CTR-MISSING"},
            {"claim_id": "CLM-003", "contract_id": None},
        ],
        schema="claim_id string, contract_id string",
    )
    contracts_df = spark.createDataFrame(
        [
            {"contract_id": "CTR-001"},
            {"contract_id": "CTR-002"},
        ],
        schema="contract_id string",
    )

    results = DQEngine().run(
        df=claims_df,
        contract=contract,
        business_date=date(2025, 1, 1),
        related_datasets={"contracts": contracts_df},
    )

    assert len(results) == 1
    result = results[0]
    assert result.rule_id == "referential.contract_id"
    assert result.passed is False
    assert result.records_checked == 2
    assert result.records_failed == 1
    assert "CTR-MISSING" in result.details


def test_freshness_parses_iso_date_strings(spark: SparkSession) -> None:
    contract = DatasetContract.model_validate(
        {
            "dataset": {
                "id": "claims",
                "name": "Claims",
                "domain": "claims",
                "tier": 1,
                "sensitivity": "confidential",
                "owner_team": "claims-analytics",
                "business_owner": "owner@example.com",
                "data_steward": "steward@example.com",
                "sla_freshness_hours": 24,
                "description": "Freshness string parsing test.",
            },
            "schema_contract": [
                {"name": "reported_date", "dtype": "string", "required": True},
            ],
            "rules": [
                {
                    "id": "freshness.reported_date",
                    "type": "freshness",
                    "column": "reported_date",
                    "max_age_hours": 24,
                    "severity": "warning",
                    "owner": "claims-analytics",
                    "description": "Reported date should be fresh.",
                    "slo": {"target_pass_rate": 0.95, "window_days": 30},
                }
            ],
        }
    )
    rule = contract.rules[0]
    df = spark.createDataFrame(
        [{"reported_date": "2025-01-01"}],
        schema="reported_date string",
    )

    result = DQEngine()._check_freshness(
        df=df,
        contract=contract,
        rule=rule,
        business_date=date(2025, 1, 1),
        _related_datasets={},
    )

    assert result.passed is True
    assert result.records_failed == 0


def test_volume_passes_with_insufficient_history_and_flags_anomaly(
    spark: SparkSession,
    tmp_path: Path,
) -> None:
    store = Metastore(tmp_path / "metastore.duckdb")
    store.bootstrap()
    contract = load_contract("contracts/contracts.contract.yaml")
    rule = next(rule for rule in contract.rules if rule.type == "volume")

    for business_date, row_count in [
        (date(2025, 1, 1), 100),
        (date(2025, 1, 2), 102),
    ]:
        run_id = store.start_run(contract.dataset.id, business_date)
        store.finish_run(run_id, status="succeeded", row_count=row_count)

    engine = DQEngine(store=store)
    small_history_df = spark.range(0, 95)
    insufficient_history_result = engine._check_volume(
        df=small_history_df,
        contract=contract,
        rule=rule,
        business_date=date(2025, 1, 3),
        _related_datasets={},
    )

    assert insufficient_history_result.passed is True
    assert "insufficient history" in insufficient_history_result.details

    run_id = store.start_run(contract.dataset.id, date(2025, 1, 3))
    store.finish_run(run_id, status="succeeded", row_count=98)

    anomaly_df = spark.range(0, 40)
    anomaly_result = engine._check_volume(
        df=anomaly_df,
        contract=contract,
        rule=rule,
        business_date=date(2025, 1, 4),
        _related_datasets={},
    )

    assert anomaly_result.passed is False
    assert "current row count 40" in anomaly_result.details
