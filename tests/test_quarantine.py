from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql.types import StringType, StructField, StructType

from src.contracts import DatasetContract
from src.dq import DQEngine
from src.metastore import Metastore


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
                "description": "Synthetic claims dataset for quarantine testing.",
            },
            "schema_contract": [
                {"name": "claim_id", "dtype": "string", "required": True},
                {"name": "contract_id", "dtype": "string", "required": True},
            ],
            "rules": [
                {
                    "id": "completeness.contract_id",
                    "type": "completeness",
                    "column": "contract_id",
                    "max_null_rate": 0.0,
                    "severity": "critical",
                    "owner": "claims-analytics",
                    "blocking": True,
                    "quarantine": True,
                    "description": "Contract id must always be populated.",
                    "slo": {"target_pass_rate": 1.0, "window_days": 30},
                }
            ],
        }
    )


def test_quarantine_captures_failing_rows_up_to_limit(tmp_path: Path) -> None:
    db_path = tmp_path / "metastore.duckdb"
    store = Metastore(db_path)
    store.bootstrap()
    run_id = store.start_run("claims", date(2025, 1, 1))
    engine = DQEngine(store=store)
    contract = build_contract()
    os.environ["PYSPARK_PYTHON"] = sys.executable
    os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable

    spark = (
        SparkSession.builder.appName("dq-quarantine-test")
        .master("local[1]")
        .getOrCreate()
    )
    try:
        rows = [
            {"claim_id": f"CLM{number:04d}", "contract_id": None}
            for number in range(1, 121)
        ]
        schema = StructType(
            [
                StructField("claim_id", StringType(), nullable=False),
                StructField("contract_id", StringType(), nullable=True),
            ]
        )
        df = spark.createDataFrame(rows, schema=schema)

        results = engine.run(
            df=df,
            contract=contract,
            business_date=date(2025, 1, 1),
            run_id=run_id,
        )

        assert len(results) == 1
        assert results[0].passed is False
        assert results[0].records_failed == 120

        quarantine_rows = store.connect().execute(
            """
            SELECT dataset_id, rule_id, business_date, row_payload
            FROM quarantine
            ORDER BY quarantine_id
            """
        ).fetchall()
        assert len(quarantine_rows) == 100
        assert all(row[0] == "claims" for row in quarantine_rows)
        assert all(row[1] == "completeness.contract_id" for row in quarantine_rows)
        assert all(str(row[2]) == "2025-01-01" for row in quarantine_rows)
        assert '"contract_id": null' in quarantine_rows[0][3]
    finally:
        spark.stop()
        store.close()
