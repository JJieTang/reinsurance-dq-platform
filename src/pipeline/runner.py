from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from pyspark import StorageLevel
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from src.certification import compute_certification
from src.contracts import DatasetContract, load_all_contracts
from src.dq import DQEngine, DQResult, profile_dataset
from src.incidents import IncidentManager
from src.metastore import Metastore

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
DEMO_START_DATE = date(2025, 1, 1)


@dataclass(slots=True)
class DatasetRunArtifacts:
    """In-memory artifacts prepared for one dataset in a pipeline run."""

    dataset_id: str
    contract: DatasetContract
    data_path: Path
    dataframe: DataFrame | None
    run_id: str
    row_count: int | None
    schema_hash: str | None
    previous_schema_hash: str | None
    schema_drift_detected: bool
    profile: dict[str, Any]
    check_results: list[DQResult]
    pass_rate: float | None
    status: str
    error_message: str | None = None


@dataclass(slots=True)
class PipelineRunArtifacts:
    """Prepared datasets for one business date."""

    business_date: date
    datasets: list[DatasetRunArtifacts]


def run_pipeline(
    business_date: date,
    dataset_ids: Sequence[str] | None,
    spark: SparkSession,
    store: Metastore,
    contracts: Sequence[DatasetContract] | None = None,
) -> PipelineRunArtifacts:
    """Load datasets, run DQ, and persist run results for one business date."""
    store.bootstrap()
    contract_list = list(contracts) if contracts is not None else load_all_contracts()
    contracts_by_id = {contract.dataset.id: contract for contract in contract_list}
    selected_ids = resolve_selected_dataset_ids(dataset_ids, contracts_by_id)
    engine = DQEngine(store=store)
    incident_manager = IncidentManager(store=store)
    loaded_frames: dict[str, DataFrame] = {}

    dataset_artifacts: list[DatasetRunArtifacts] = []
    try:
        for dataset_id in selected_ids:
            contract = contracts_by_id[dataset_id]
            run_id = store.start_run(dataset_id, business_date)
            data_path = dataset_file_path(dataset_id, business_date)
            previous_schema_hash = store.get_dataset_schema_hash(dataset_id)

            try:
                related_frames = load_related_datasets_for_dataset(
                    dataset_id=dataset_id,
                    contracts_by_id=contracts_by_id,
                    business_date=business_date,
                    spark=spark,
                    loaded_frames=loaded_frames,
                )
                dataframe = related_frames[dataset_id]
                row_count = dataframe.count()
                schema_hash = compute_schema_hash(dataframe)
                schema_drift_detected = (
                    previous_schema_hash is not None and previous_schema_hash != schema_hash
                )
                profile = profile_dataset(dataframe, business_date, row_count=row_count)
                check_results = engine.run(
                    df=dataframe,
                    contract=contract,
                    business_date=business_date,
                    related_datasets=related_frames,
                    run_id=run_id,
                )
                if schema_drift_detected:
                    check_results.append(
                        build_schema_drift_result(
                            business_date=business_date,
                            previous_schema_hash=previous_schema_hash,
                            current_schema_hash=schema_hash,
                        )
                    )
                pass_rate = calculate_pass_rate(check_results)
                persist_dataset_run(
                    store=store,
                    dataset_id=dataset_id,
                    run_id=run_id,
                    business_date=business_date,
                    data_path=dataset_path_for(dataset_id, business_date),
                    schema_hash=schema_hash,
                    row_count=row_count,
                    pass_rate=pass_rate,
                    check_results=check_results,
                    profile=profile,
                    incident_manager=incident_manager,
                )
                status = "succeeded"
                error_message = None
            except FileNotFoundError as exc:
                error_message = str(exc)
                store.finish_run(
                    run_id=run_id,
                    status="failed",
                    error_message=error_message,
                )
                dataset_artifacts.append(
                    DatasetRunArtifacts(
                        dataset_id=dataset_id,
                        contract=contract,
                        data_path=data_path,
                        dataframe=None,
                        run_id=run_id,
                        row_count=None,
                        schema_hash=None,
                        previous_schema_hash=previous_schema_hash,
                        schema_drift_detected=False,
                        profile={},
                        check_results=[],
                        pass_rate=None,
                        status="failed",
                        error_message=error_message,
                    )
                )
                continue
            except Exception as exc:
                error_message = str(exc)
                store.finish_run(
                    run_id=run_id,
                    status="failed",
                    error_message=error_message,
                )
                raise

            dataset_artifacts.append(
                DatasetRunArtifacts(
                    dataset_id=dataset_id,
                    contract=contract,
                    data_path=data_path,
                    dataframe=dataframe,
                    run_id=run_id,
                    row_count=row_count,
                    schema_hash=schema_hash,
                    previous_schema_hash=previous_schema_hash,
                    schema_drift_detected=schema_drift_detected,
                    profile=profile,
                    check_results=check_results,
                    pass_rate=pass_rate,
                    status=status,
                    error_message=error_message,
                )
            )
    finally:
        for dataframe in loaded_frames.values():
            dataframe.unpersist()

    return PipelineRunArtifacts(
        business_date=business_date,
        datasets=dataset_artifacts,
    )


def resolve_selected_dataset_ids(
    dataset_ids: Sequence[str] | None,
    contracts_by_id: dict[str, DatasetContract],
) -> list[str]:
    """Validate requested dataset ids and preserve user-provided order."""
    if not dataset_ids:
        return list(contracts_by_id)

    unknown_ids = sorted(set(dataset_ids) - set(contracts_by_id))
    if unknown_ids:
        raise ValueError(f"Unknown dataset ids: {', '.join(unknown_ids)}")

    ordered_ids: list[str] = []
    seen_ids: set[str] = set()
    for dataset_id in dataset_ids:
        if dataset_id not in seen_ids:
            ordered_ids.append(dataset_id)
            seen_ids.add(dataset_id)
    return ordered_ids


def resolve_required_dataset_ids(
    dataset_ids: Sequence[str],
    contracts_by_id: dict[str, DatasetContract],
) -> list[str]:
    """Expand selected datasets with any reference datasets needed by DQ rules later."""
    required_ids: list[str] = []
    pending_ids = list(dataset_ids)
    seen_ids: set[str] = set()

    while pending_ids:
        dataset_id = pending_ids.pop(0)
        if dataset_id in seen_ids:
            continue

        seen_ids.add(dataset_id)
        required_ids.append(dataset_id)
        contract = contracts_by_id[dataset_id]

        for rule in contract.rules:
            reference = rule.references
            if reference is not None and reference.dataset not in seen_ids:
                if reference.dataset not in contracts_by_id:
                    raise ValueError(
                        f"Dataset '{dataset_id}' references unknown dataset "
                        f"'{reference.dataset}'"
                    )
                pending_ids.append(reference.dataset)

    return required_ids


def load_related_datasets(
    dataset_ids: Sequence[str],
    contracts_by_id: dict[str, DatasetContract],
    business_date: date,
    spark: SparkSession,
) -> dict[str, DataFrame]:
    """Load every selected dataset and its rule dependencies for one business date."""
    required_ids = resolve_required_dataset_ids(dataset_ids, contracts_by_id)
    return {
        dataset_id: load_dataset_frame(
            spark=spark,
            dataset_id=dataset_id,
            contract=contracts_by_id[dataset_id],
            business_date=business_date,
        )
        for dataset_id in required_ids
    }


def load_related_datasets_for_dataset(
    dataset_id: str,
    contracts_by_id: dict[str, DatasetContract],
    business_date: date,
    spark: SparkSession,
    loaded_frames: dict[str, DataFrame],
) -> dict[str, DataFrame]:
    """Load one selected dataset and its dependencies, reusing cached Spark frames."""
    required_ids = resolve_required_dataset_ids([dataset_id], contracts_by_id)
    for required_id in required_ids:
        if required_id in loaded_frames:
            continue
        dataframe = load_dataset_frame(
            spark=spark,
            dataset_id=required_id,
            contract=contracts_by_id[required_id],
            business_date=business_date,
        )
        dataframe.persist(StorageLevel.MEMORY_AND_DISK)
        loaded_frames[required_id] = dataframe
    return {required_id: loaded_frames[required_id] for required_id in required_ids}


def load_dataset_frame(
    spark: SparkSession,
    dataset_id: str,
    contract: DatasetContract,
    business_date: date,
) -> DataFrame:
    """Read the raw CSV for one dataset and coerce declared columns to contract types."""
    data_path = dataset_path_for(dataset_id, business_date)
    dataframe = spark.read.option("header", True).csv(str(data_path))
    return cast_columns_to_contract(dataframe, contract)


def dataset_path_for(dataset_id: str, business_date: date) -> Path:
    """Resolve the raw CSV path that corresponds to a business date."""
    path = dataset_file_path(dataset_id, business_date)
    if not path.exists():
        raise FileNotFoundError(f"Missing raw dataset for {dataset_id}: {path}")
    return path


def dataset_file_path(dataset_id: str, business_date: date) -> Path:
    """Build the expected raw CSV path even if the file is missing."""
    day_number = business_date_to_day_number(business_date)
    return RAW_DATA_DIR / f"day_{day_number}" / f"{dataset_id}.csv"


def business_date_to_day_number(
    business_date: date,
    demo_start_date: date = DEMO_START_DATE,
) -> int:
    """Map a business date to the demo's day_N folder numbering."""
    day_number = (business_date - demo_start_date).days + 1
    if day_number < 1:
        raise ValueError(
            f"business_date {business_date.isoformat()} is before demo start "
            f"{demo_start_date.isoformat()}"
        )
    return day_number


def cast_columns_to_contract(df: DataFrame, contract: DatasetContract) -> DataFrame:
    """Cast declared columns without dropping unexpected columns so drift stays visible."""
    result = df
    for column in contract.schema_contract:
        if column.name not in result.columns:
            continue

        if column.dtype == "date":
            result = result.withColumn(column.name, F.to_date(F.col(column.name)))
            continue

        result = result.withColumn(column.name, F.col(column.name).cast(column.dtype))

    return result


def compute_schema_hash(df: DataFrame) -> str:
    """Create a stable schema fingerprint for later drift comparison."""
    schema_payload = [
        {
            "name": field.name,
            "dtype": field.dataType.simpleString(),
            "nullable": field.nullable,
        }
        for field in df.schema.fields
    ]
    encoded_payload = json.dumps(schema_payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded_payload).hexdigest()


def calculate_pass_rate(check_results: Sequence[DQResult]) -> float:
    """Summarize a dataset run as the share of checks that passed."""
    if not check_results:
        return 1.0
    passed_checks = sum(1 for result in check_results if result.passed)
    return passed_checks / len(check_results)


def persist_dataset_run(
    store: Metastore,
    dataset_id: str,
    run_id: str,
    business_date: date,
    data_path: Path,
    schema_hash: str,
    row_count: int,
    pass_rate: float,
    check_results: Sequence[DQResult],
    profile: Mapping[str, Any],
    incident_manager: IncidentManager | None = None,
) -> None:
    """Write one dataset run and all of its checks to the metastore."""
    with store.transaction():
        store.update_dataset_runtime_metadata(
            dataset_id=dataset_id,
            source_path=str(data_path),
            schema_hash=schema_hash,
        )
        for column_profile in profile.get("columns", []):
            store.upsert_column_profile(
                dataset_id=dataset_id,
                profile=column_profile,
                run_id=run_id,
            )
        for check_result in check_results:
            store.record_check(
                run_id=run_id,
                dataset_id=dataset_id,
                check_result=check_result.as_record(),
            )
        if incident_manager is not None:
            incident_manager.reconcile(
                run_id=run_id,
                dataset_id=dataset_id,
                business_date=business_date,
                check_results=check_results,
            )
        store.finish_run(
            run_id=run_id,
            status="succeeded",
            row_count=row_count,
            schema_hash=schema_hash,
            pass_rate=pass_rate,
        )
        compute_certification(
            dataset_id=dataset_id,
            store=store,
            as_of_date=business_date,
        )


def build_schema_drift_result(
    business_date: date,
    previous_schema_hash: str | None,
    current_schema_hash: str,
) -> DQResult:
    """Create a persisted check result that makes schema drift visible in the metastore."""
    return DQResult(
        rule_id="system.schema_drift",
        rule_name="Schema drift compared with previous run",
        rule_type="schema_drift",
        severity="warning",
        column_ref=None,
        passed=False,
        records_checked=1,
        records_failed=1,
        failure_rate=1.0,
        threshold="schema hash must match previous run",
        details=(
            f"previous schema hash={previous_schema_hash}; "
            f"current schema hash={current_schema_hash}"
        ),
        checked_at=datetime.now(timezone.utc),
        business_date=business_date,
    )
