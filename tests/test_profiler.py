from __future__ import annotations

import os
import sys
from datetime import date

import pytest
from pyspark.sql import SparkSession
from pyspark.sql.types import DoubleType, StringType, StructField, StructType

from src.dq import profile_dataset


@pytest.fixture(scope="module")
def spark() -> SparkSession:
    os.environ["PYSPARK_PYTHON"] = sys.executable
    os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable
    session = SparkSession.builder.appName("profiler-tests").master("local[1]").getOrCreate()
    try:
        yield session
    finally:
        session.stop()


def test_profile_dataset_computes_column_stats(spark: SparkSession) -> None:
    df = spark.createDataFrame(
        [
            {"claim_id": "CLM1", "email_address": "a@example.com", "loss_ratio": 0.1},
            {"claim_id": "CLM2", "email_address": None, "loss_ratio": None},
            {"claim_id": "CLM2", "email_address": "b@example.com", "loss_ratio": 0.2},
        ]
    )

    profile = profile_dataset(df, date(2025, 1, 1), row_count=3)
    columns = {column["column_name"]: column for column in profile["columns"]}

    assert profile["status"] == "completed"
    assert profile["row_count"] == 3
    assert columns["claim_id"]["distinct_count"] == 2
    assert columns["email_address"]["null_rate"] == pytest.approx(1 / 3)
    assert columns["email_address"]["pii_flag"] is True
    assert columns["loss_ratio"]["sample_values"] == ["0.1", "0.2"]


def test_profile_dataset_handles_empty_dataset_gracefully(spark: SparkSession) -> None:
    schema = StructType(
        [
            StructField("claim_id", StringType(), nullable=False),
            StructField("loss_ratio", DoubleType(), nullable=True),
        ]
    )
    df = spark.createDataFrame([], schema=schema)

    profile = profile_dataset(df, date(2025, 1, 2))
    columns = {column["column_name"]: column for column in profile["columns"]}

    assert profile["status"] == "completed"
    assert profile["row_count"] == 0
    assert profile["column_count"] == 2
    assert profile["details"] == "Profiled 2 columns from an empty dataset."
    assert columns["claim_id"]["null_rate"] == 0.0
    assert columns["claim_id"]["distinct_count"] == 0
    assert columns["claim_id"]["sample_values"] == []


def test_profile_dataset_handles_all_null_column_without_fake_samples(
    spark: SparkSession,
) -> None:
    schema = StructType(
        [
            StructField("claim_id", StringType(), nullable=False),
            StructField("loss_ratio", DoubleType(), nullable=True),
        ]
    )
    df = spark.createDataFrame(
        [
            {"claim_id": "CLM1", "loss_ratio": None},
            {"claim_id": "CLM2", "loss_ratio": None},
        ],
        schema=schema,
    )

    profile = profile_dataset(df, date(2025, 1, 3), row_count=2)
    columns = {column["column_name"]: column for column in profile["columns"]}

    assert columns["loss_ratio"]["null_rate"] == 1.0
    assert columns["loss_ratio"]["distinct_count"] == 0
    assert columns["loss_ratio"]["sample_values"] == []
    assert profile["details"] == "Profiled 2 columns across 2 rows."
