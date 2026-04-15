from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import pytest
from pyspark.sql import SparkSession

from src.contracts import DatasetContract
from src.metastore import Metastore
from src.pipeline import runner


@pytest.fixture(scope="module")
def spark() -> SparkSession:
    os.environ["PYSPARK_PYTHON"] = sys.executable
    os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable
    session = SparkSession.builder.appName("pipeline-smoke-tests").master("local[1]").getOrCreate()
    try:
        yield session
    finally:
        session.stop()


def build_contract() -> DatasetContract:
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
                "description": "Claims smoke test dataset.",
            },
            "schema_contract": [
                {"name": "claim_id", "dtype": "string", "required": True, "glossary_term": "claim_id"},
                {"name": "contract_id", "dtype": "string", "required": True, "glossary_term": "contract_id"},
            ],
            "rules": [
                {
                    "id": "schema_contract.claims",
                    "type": "schema_contract",
                    "severity": "critical",
                    "owner": "claims-analytics",
                    "description": "Schema should match.",
                    "slo": {"target_pass_rate": 1.0, "window_days": 30},
                },
                {
                    "id": "completeness.claim_id",
                    "type": "completeness",
                    "column": "claim_id",
                    "max_null_rate": 0.0,
                    "severity": "critical",
                    "owner": "claims-analytics",
                    "description": "Claim id must be populated.",
                    "slo": {"target_pass_rate": 1.0, "window_days": 30},
                },
            ],
        }
    )


def test_run_pipeline_persists_incident_and_certification(
    tmp_path: Path,
    spark: SparkSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw_dir = tmp_path / "data" / "raw" / "day_1"
    raw_dir.mkdir(parents=True)
    (raw_dir / "claims.csv").write_text("claim_id,contract_id\n,CTR00001\n", encoding="utf-8")

    monkeypatch.setattr(runner, "RAW_DATA_DIR", tmp_path / "data" / "raw")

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
            "description": "Claims smoke test dataset.",
            "glossary_coverage": 1.0,
        }
    )

    artifacts = runner.run_pipeline(
        business_date=date(2025, 1, 1),
        dataset_ids=["claims"],
        spark=spark,
        store=store,
        contracts=[build_contract()],
    )

    assert len(artifacts.datasets) == 1
    assert artifacts.datasets[0].status == "succeeded"

    incident_row = store.connect().execute(
        """
        SELECT status, dataset_id, rule_id
        FROM incidents
        """
    ).fetchone()
    dataset_row = store.connect().execute(
        """
        SELECT certification
        FROM datasets
        WHERE dataset_id = 'claims'
        """
    ).fetchone()

    assert incident_row == ("open", "claims", "completeness.claim_id")
    assert dataset_row == ("silver",)
