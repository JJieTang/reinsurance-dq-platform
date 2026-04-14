from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from statistics import mean, stdev
from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from src.contracts.models import DatasetContract, RuleContract, SchemaContract
from src.metastore.store import Metastore


@dataclass(slots=True)
class DQResult:
    """Structured result for a single rule evaluation."""

    rule_id: str
    rule_name: str
    rule_type: str
    severity: str
    column_ref: str | None
    passed: bool
    records_checked: int
    records_failed: int
    failure_rate: float
    threshold: str | None
    details: str
    checked_at: datetime
    business_date: date

    def as_record(self) -> dict[str, Any]:
        """Return a dict shape that can be stored in DuckDB later."""
        return asdict(self)


class DQEngine:
    """Run declarative data quality rules against a Spark DataFrame."""

    def __init__(self, store: Metastore | None = None) -> None:
        self.store = store
        self._handlers = {
            "schema_contract": self._check_schema_contract,
            "completeness": self._check_completeness,
            "uniqueness": self._check_uniqueness,
            "range": self._check_range,
            "enum": self._check_enum,
            "regex": self._check_regex,
            "date_consistency": self._check_date_consistency,
            "referential_integrity": self._check_referential_integrity,
            "freshness": self._check_freshness,
            "volume": self._check_volume,
        }

    def run(
        self,
        df: DataFrame,
        contract: DatasetContract,
        business_date: date,
        related_datasets: dict[str, DataFrame] | None = None,
        run_id: str | None = None,
    ) -> list[DQResult]:
        """Evaluate every rule declared in the contract for one business date."""
        context = related_datasets or {}
        results: list[DQResult] = []

        for rule in contract.rules:
            handler = self._handlers.get(rule.type)
            if handler is None:
                raise ValueError(f"Unsupported rule type: {rule.type}")
            result = handler(df, contract, rule, business_date, context)
            results.append(result)
            self._capture_quarantine_rows(
                df=df,
                contract=contract,
                rule=rule,
                result=result,
                business_date=business_date,
                related_datasets=context,
                run_id=run_id,
            )

        return results

    def _check_schema_contract(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        declared_columns = {column.name: column for column in contract.schema_contract}
        actual_columns = {field.name: field.dataType.simpleString() for field in df.schema.fields}

        missing_columns = sorted(set(declared_columns) - set(actual_columns))
        unexpected_columns = sorted(set(actual_columns) - set(declared_columns))
        dtype_mismatches = [
            (
                column.name,
                column.dtype,
                actual_columns[column.name],
            )
            for column in contract.schema_contract
            if column.name in actual_columns
            and not _dtypes_match(column.dtype, actual_columns[column.name])
        ]

        details = self._build_schema_details(missing_columns, unexpected_columns, dtype_mismatches)
        passed = not missing_columns and not unexpected_columns and not dtype_mismatches

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=len(contract.schema_contract),
            records_failed=len(missing_columns) + len(unexpected_columns) + len(dtype_mismatches),
            threshold="schema must exactly match contract",
            details=details,
        )

    def _check_completeness(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del contract
        column_name = rule.column
        if column_name is None:
            raise ValueError("completeness rule requires a column")
        if column_name not in df.columns:
            return self._build_missing_column_result(df, rule, business_date)

        summary = (
            df.select(
                F.count(F.lit(1)).alias("records_checked"),
                F.sum(F.when(self._missing_value_expression(df, column_name), 1).otherwise(0)).alias(
                    "records_failed"
                ),
            )
            .collect()[0]
        )
        records_checked = int(summary["records_checked"])
        records_failed = int(summary["records_failed"] or 0)
        max_null_rate = rule.max_null_rate if rule.max_null_rate is not None else 0.0
        failure_rate = 0.0 if records_checked == 0 else records_failed / records_checked
        passed = failure_rate <= max_null_rate

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=records_checked,
            records_failed=records_failed,
            threshold=f"null rate <= {max_null_rate:.4f}",
            details=(
                f"column {column_name} null rate {failure_rate:.4f} "
                f"({records_failed}/{records_checked} rows)"
            ),
        )

    def _check_uniqueness(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del contract
        column_name = rule.column
        if column_name is None:
            raise ValueError("uniqueness rule requires a column")
        if column_name not in df.columns:
            return self._build_missing_column_result(df, rule, business_date)

        records_checked = df.count()
        duplicate_groups = (
            df.where(F.col(column_name).isNotNull())
            .groupBy(column_name)
            .count()
            .where(F.col("count") > 1)
        )
        duplicate_summary = duplicate_groups.agg(
            F.count(F.lit(1)).alias("duplicate_keys"),
            F.sum(F.col("count")).alias("records_failed"),
            F.slice(F.sort_array(F.collect_set(F.col(column_name))), 1, 5).alias("sample_duplicates"),
        ).collect()[0]
        duplicate_keys = int(duplicate_summary["duplicate_keys"])
        records_failed = int(duplicate_summary["records_failed"] or 0)
        sample_duplicates = duplicate_summary["sample_duplicates"] or []
        passed = records_failed == 0

        duplicate_preview = ", ".join(str(value) for value in sample_duplicates) or "none"
        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=records_checked,
            records_failed=records_failed,
            threshold="duplicate rows = 0",
            details=(
                f"column {column_name} has {duplicate_keys} duplicate key groups; "
                f"sample values: {duplicate_preview}"
            ),
        )

    def _check_range(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del contract
        column_name = rule.column
        if column_name is None:
            raise ValueError("range rule requires a column")
        if column_name not in df.columns:
            return self._build_missing_column_result(df, rule, business_date)

        applicable_rows = df.where(~self._missing_value_expression(df, column_name))
        failure_condition: Any = F.lit(False)
        if rule.min_value is not None:
            failure_condition = failure_condition | (F.col(column_name) < F.lit(rule.min_value))
        if rule.max_value is not None:
            failure_condition = failure_condition | (F.col(column_name) > F.lit(rule.max_value))

        records_checked, records_failed = self._summarize_condition(
            applicable_rows,
            failure_condition,
        )
        min_text = "-inf" if rule.min_value is None else f"{rule.min_value:g}"
        max_text = "inf" if rule.max_value is None else f"{rule.max_value:g}"
        passed = records_failed == 0

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=records_checked,
            records_failed=records_failed,
            threshold=f"{min_text} <= {column_name} <= {max_text}",
            details=(
                f"column {column_name} range check found {records_failed} failures "
                f"across {records_checked} non-null rows"
            ),
        )

    def _check_enum(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del contract
        column_name = rule.column
        if column_name is None:
            raise ValueError("enum rule requires a column")
        if column_name not in df.columns:
            return self._build_missing_column_result(df, rule, business_date)

        allowed_values = rule.allowed_values or []
        applicable_rows = df.where(~self._missing_value_expression(df, column_name))
        records_checked, records_failed = self._summarize_condition(
            applicable_rows,
            ~F.col(column_name).isin(allowed_values),
        )
        invalid_values = [
            row[column_name]
            for row in (
                applicable_rows.where(~F.col(column_name).isin(allowed_values))
                .select(column_name)
                .distinct()
                .orderBy(F.col(column_name))
                .limit(5)
                .collect()
            )
        ]
        invalid_preview = ", ".join(str(value) for value in invalid_values) or "none"
        passed = records_failed == 0

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=records_checked,
            records_failed=records_failed,
            threshold=f"allowed values in {allowed_values}",
            details=(
                f"column {column_name} has {records_failed} values outside the enum; "
                f"sample invalid values: {invalid_preview}"
            ),
        )

    def _check_regex(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del contract
        column_name = rule.column
        if column_name is None:
            raise ValueError("regex rule requires a column")
        if column_name not in df.columns:
            return self._build_missing_column_result(df, rule, business_date)

        pattern = rule.pattern or ""
        applicable_rows = df.where(~self._missing_value_expression(df, column_name))
        records_checked, records_failed = self._summarize_condition(
            applicable_rows,
            ~F.col(column_name).cast("string").rlike(pattern),
        )
        invalid_values = [
            row[column_name]
            for row in (
                applicable_rows.where(~F.col(column_name).cast("string").rlike(pattern))
                .select(column_name)
                .distinct()
                .orderBy(F.col(column_name))
                .limit(5)
                .collect()
            )
        ]
        invalid_preview = ", ".join(str(value) for value in invalid_values) or "none"
        passed = records_failed == 0

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=records_checked,
            records_failed=records_failed,
            threshold=f"regex match {pattern}",
            details=(
                f"column {column_name} has {records_failed} regex mismatches; "
                f"sample invalid values: {invalid_preview}"
            ),
        )

    def _check_date_consistency(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del contract
        start_column = rule.start_column
        end_column = rule.end_column
        if start_column is None or end_column is None:
            raise ValueError("date_consistency rule requires start_column and end_column")

        missing_columns = [column for column in (start_column, end_column) if column not in df.columns]
        if missing_columns:
            return self._build_missing_columns_result(df, rule, business_date, missing_columns)

        applicable_rows = df.where(
            F.col(start_column).isNotNull() & F.col(end_column).isNotNull()
        )
        records_checked, records_failed = self._summarize_condition(
            applicable_rows,
            F.col(end_column) <= F.col(start_column),
        )
        failing_pairs = [
            (row[start_column], row[end_column])
            for row in (
                applicable_rows.where(F.col(end_column) <= F.col(start_column))
                .select(start_column, end_column)
                .limit(5)
                .collect()
            )
        ]
        sample_pairs = ", ".join(f"{start}->{end}" for start, end in failing_pairs) or "none"
        passed = records_failed == 0

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=records_checked,
            records_failed=records_failed,
            threshold=f"{end_column} > {start_column}",
            details=(
                f"date consistency found {records_failed} invalid rows; "
                f"sample invalid pairs: {sample_pairs}"
            ),
        )

    def _check_referential_integrity(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del contract
        column_name = rule.column
        reference = rule.references
        if column_name is None or reference is None:
            raise ValueError("referential_integrity rule requires a column and references")
        if column_name not in df.columns:
            return self._build_missing_column_result(df, rule, business_date)
        if reference.dataset not in related_datasets:
            raise ValueError(
                f"referential_integrity rule '{rule.id}' requires related dataset "
                f"'{reference.dataset}' in the run context"
            )

        reference_df = related_datasets[reference.dataset]
        if reference.column not in reference_df.columns:
            raise ValueError(
                f"referential_integrity rule '{rule.id}' requires reference column "
                f"'{reference.column}' in dataset '{reference.dataset}'"
            )

        source_rows = df.where(~self._missing_value_expression(df, column_name)).alias("source")
        reference_keys = (
            reference_df.where(~self._missing_value_expression(reference_df, reference.column))
            .select(F.col(reference.column).alias(reference.column))
            .distinct()
            .alias("reference")
        )
        join_condition = F.col(f"source.{column_name}") == F.col(f"reference.{reference.column}")
        failing_rows = source_rows.join(reference_keys, join_condition, "left_anti")
        records_checked = source_rows.count()
        records_failed = failing_rows.count()
        sample_missing_keys = [
            row[column_name]
            for row in (
                failing_rows.select(column_name)
                .distinct()
                .orderBy(F.col(column_name))
                .limit(5)
                .collect()
            )
        ]
        sample_preview = ", ".join(str(value) for value in sample_missing_keys) or "none"
        passed = records_failed == 0

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=records_checked,
            records_failed=records_failed,
            threshold=f"{column_name} must exist in {reference.dataset}.{reference.column}",
            details=(
                f"found {records_failed} rows whose {column_name} values are missing from "
                f"{reference.dataset}.{reference.column}; sample keys: {sample_preview}"
            ),
        )

    def _check_volume(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        if self.store is None:
            raise ValueError("volume rules require a Metastore instance on DQEngine")
        if rule.baseline != "rolling_mean_7d":
            raise ValueError(f"unsupported volume baseline: {rule.baseline}")

        current_row_count = df.count()
        history = self.store.get_recent_row_counts(contract.dataset.id, business_date, limit=7)
        minimum_history = 3
        sigma = rule.tolerance_sigma if rule.tolerance_sigma is not None else 3.0

        if len(history) < minimum_history:
            return self._build_result(
                rule=rule,
                business_date=business_date,
                passed=True,
                records_checked=1,
                records_failed=0,
                threshold=f"rolling mean +/- {sigma:g} sigma",
                details=(
                    f"insufficient history for volume baseline: found {len(history)} prior runs, "
                    f"need at least {minimum_history}; current row count is {current_row_count}"
                ),
            )

        baseline_mean = mean(history)
        baseline_stddev = stdev(history)
        lower_bound = baseline_mean - (sigma * baseline_stddev)
        upper_bound = baseline_mean + (sigma * baseline_stddev)
        if baseline_stddev == 0:
            # A perfectly flat history means any deviation is anomalous.
            passed = current_row_count == int(baseline_mean)
        else:
            passed = lower_bound <= current_row_count <= upper_bound

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=1,
            records_failed=0 if passed else 1,
            threshold=f"{lower_bound:.2f} <= row_count <= {upper_bound:.2f}",
            details=(
                f"current row count {current_row_count}; baseline mean {baseline_mean:.2f}; "
                f"baseline stddev {baseline_stddev:.2f}; history={history}"
            ),
        )

    def _check_freshness(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        _related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del contract
        column_name = rule.column
        max_age_hours = rule.max_age_hours
        if column_name is None or max_age_hours is None:
            raise ValueError("freshness rule requires a column and max_age_hours")
        if column_name not in df.columns:
            return self._build_missing_column_result(df, rule, business_date)

        latest_value = (
            df.where(~self._missing_value_expression(df, column_name))
            .select(F.max(F.col(column_name)).alias("latest_value"))
            .collect()[0]["latest_value"]
        )
        if latest_value is None:
            return self._build_result(
                rule=rule,
                business_date=business_date,
                passed=False,
                records_checked=0,
                records_failed=0,
                threshold=f"max age <= {max_age_hours} hours",
                details=f"column {column_name} has no non-null values for freshness evaluation",
            )

        latest_timestamp = _coerce_to_utc_datetime(latest_value)
        business_timestamp = datetime.combine(
            business_date,
            datetime.max.time(),
            tzinfo=timezone.utc,
        )
        age_hours = (business_timestamp - latest_timestamp).total_seconds() / 3600
        passed = age_hours <= max_age_hours

        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=passed,
            records_checked=1,
            records_failed=0 if passed else 1,
            threshold=f"max age <= {max_age_hours} hours",
            details=(
                f"latest {column_name} value is {latest_value}; "
                f"freshness age is {age_hours:.2f} hours"
            ),
        )

    def _build_result(
        self,
        rule: RuleContract,
        business_date: date,
        passed: bool,
        records_checked: int,
        records_failed: int,
        threshold: str | None,
        details: str,
    ) -> DQResult:
        failure_rate = 0.0 if records_checked == 0 else records_failed / records_checked
        return DQResult(
            rule_id=rule.id,
            rule_name=rule.description,
            rule_type=rule.type,
            severity=rule.severity,
            column_ref=self._resolve_column_ref(rule),
            passed=passed,
            records_checked=records_checked,
            records_failed=records_failed,
            failure_rate=failure_rate,
            threshold=threshold,
            details=details,
            checked_at=_utc_now(),
            business_date=business_date,
        )

    def _capture_quarantine_rows(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        result: DQResult,
        business_date: date,
        related_datasets: dict[str, DataFrame],
        run_id: str | None,
    ) -> None:
        if (
            not rule.quarantine
            or result.passed
            or self.store is None
            or run_id is None
            or result.records_failed == 0
        ):
            return

        sample_df = self._build_quarantine_frame(df, rule, related_datasets)
        if sample_df is None:
            return

        row_payloads = [row.asDict(recursive=True) for row in sample_df.limit(100).collect()]
        if not row_payloads:
            return

        self.store.record_quarantine(
            run_id=run_id,
            dataset_id=contract.dataset.id,
            rule_id=rule.id,
            business_date=business_date,
            row_payloads=row_payloads,
        )

    def _build_quarantine_frame(
        self,
        df: DataFrame,
        rule: RuleContract,
        related_datasets: dict[str, DataFrame],
    ) -> DataFrame | None:
        if rule.type == "completeness":
            column_name = rule.column
            if column_name is None or column_name not in df.columns:
                return None
            return df.where(self._missing_value_expression(df, column_name))

        if rule.type == "uniqueness":
            column_name = rule.column
            if column_name is None or column_name not in df.columns:
                return None
            duplicate_keys = (
                df.where(F.col(column_name).isNotNull())
                .groupBy(column_name)
                .count()
                .where(F.col("count") > 1)
                .select(column_name)
            )
            return df.where(F.col(column_name).isNotNull()).join(duplicate_keys, column_name, "inner")

        if rule.type == "range":
            column_name = rule.column
            if column_name is None or column_name not in df.columns:
                return None
            applicable_rows = df.where(~self._missing_value_expression(df, column_name))
            failure_condition: Any = F.lit(False)
            if rule.min_value is not None:
                failure_condition = failure_condition | (F.col(column_name) < F.lit(rule.min_value))
            if rule.max_value is not None:
                failure_condition = failure_condition | (F.col(column_name) > F.lit(rule.max_value))
            return applicable_rows.where(failure_condition)

        if rule.type == "enum":
            column_name = rule.column
            if column_name is None or column_name not in df.columns:
                return None
            allowed_values = rule.allowed_values or []
            return df.where(~self._missing_value_expression(df, column_name)).where(
                ~F.col(column_name).isin(allowed_values)
            )

        if rule.type == "regex":
            column_name = rule.column
            if column_name is None or column_name not in df.columns:
                return None
            pattern = rule.pattern or ""
            return df.where(~self._missing_value_expression(df, column_name)).where(
                ~F.col(column_name).cast("string").rlike(pattern)
            )

        if rule.type == "date_consistency":
            start_column = rule.start_column
            end_column = rule.end_column
            if (
                start_column is None
                or end_column is None
                or start_column not in df.columns
                or end_column not in df.columns
            ):
                return None
            return df.where(F.col(start_column).isNotNull() & F.col(end_column).isNotNull()).where(
                F.col(end_column) <= F.col(start_column)
            )

        if rule.type == "referential_integrity":
            column_name = rule.column
            reference = rule.references
            if column_name is None or reference is None or column_name not in df.columns:
                return None
            reference_df = related_datasets.get(reference.dataset)
            if reference_df is None or reference.column not in reference_df.columns:
                return None
            source_rows = df.where(~self._missing_value_expression(df, column_name)).alias("source")
            reference_keys = (
                reference_df.where(~self._missing_value_expression(reference_df, reference.column))
                .select(F.col(reference.column).alias(reference.column))
                .distinct()
                .alias("reference")
            )
            join_condition = F.col(f"source.{column_name}") == F.col(f"reference.{reference.column}")
            return source_rows.join(reference_keys, join_condition, "left_anti")

        return None

    def _build_schema_details(
        self,
        missing_columns: list[str],
        unexpected_columns: list[str],
        dtype_mismatches: list[tuple[str, str, str]],
    ) -> str:
        issues: list[str] = []
        if missing_columns:
            issues.append(f"missing columns: {', '.join(missing_columns)}")
        if unexpected_columns:
            issues.append(f"unexpected columns: {', '.join(unexpected_columns)}")
        if dtype_mismatches:
            mismatch_text = ", ".join(
                f"{name} expected {expected} got {actual}"
                for name, expected, actual in dtype_mismatches
            )
            issues.append(f"type mismatches: {mismatch_text}")
        return "; ".join(issues) if issues else "schema matches contract"

    def _resolve_column_ref(self, rule: RuleContract) -> str | None:
        if rule.column:
            return rule.column
        if rule.start_column and rule.end_column:
            return f"{rule.start_column}->{rule.end_column}"
        if rule.references:
            return f"{rule.references.dataset}.{rule.references.column}"
        return None

    def _missing_value_expression(self, df: DataFrame, column_name: str) -> Any:
        field = df.schema[column_name]
        expression = F.col(column_name).isNull()
        if field.dataType.simpleString() in {"double", "float"}:
            expression = expression | F.isnan(F.col(column_name))
        return expression

    def _build_missing_column_result(
        self,
        df: DataFrame,
        rule: RuleContract,
        business_date: date,
    ) -> DQResult:
        records_checked = df.count()
        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=False,
            records_checked=records_checked,
            records_failed=records_checked,
            threshold="column must exist",
            details=f"column {rule.column} is missing from dataframe",
        )

    def _build_missing_columns_result(
        self,
        df: DataFrame,
        rule: RuleContract,
        business_date: date,
        missing_columns: list[str],
    ) -> DQResult:
        records_checked = df.count()
        return self._build_result(
            rule=rule,
            business_date=business_date,
            passed=False,
            records_checked=records_checked,
            records_failed=records_checked,
            threshold="all referenced columns must exist",
            details=f"missing columns: {', '.join(missing_columns)}",
        )

    def _summarize_condition(
        self,
        df: DataFrame,
        failure_condition: Any,
    ) -> tuple[int, int]:
        summary = df.select(
            F.count(F.lit(1)).alias("records_checked"),
            F.sum(F.when(failure_condition, 1).otherwise(0)).alias("records_failed"),
        ).collect()[0]
        return int(summary["records_checked"]), int(summary["records_failed"] or 0)


def expected_schema(contract: DatasetContract) -> list[tuple[str, str]]:
    """Expose the declared schema shape for profiler/pipeline code."""
    return [(column.name, column.dtype) for column in contract.schema_contract]


def required_columns(contract: DatasetContract) -> list[SchemaContract]:
    """Return the subset of schema columns marked as required."""
    return [column for column in contract.schema_contract if column.required]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _coerce_to_utc_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("Cannot coerce an empty string to datetime")

        iso_text = text.replace("Z", "+00:00")
        try:
            parsed_datetime = datetime.fromisoformat(iso_text)
        except ValueError:
            parsed_date = date.fromisoformat(text)
            return datetime.combine(parsed_date, datetime.min.time(), tzinfo=timezone.utc)

        if parsed_datetime.tzinfo is None:
            return parsed_datetime.replace(tzinfo=timezone.utc)
        return parsed_datetime.astimezone(timezone.utc)
    raise TypeError(f"Unsupported freshness value type: {type(value)!r}")


def _dtypes_match(expected_dtype: str, actual_dtype: str) -> bool:
    return _normalize_dtype(expected_dtype) == _normalize_dtype(actual_dtype)


def _normalize_dtype(dtype: str) -> str:
    text = dtype.strip().lower()
    if text.startswith("decimal("):
        return "decimal"

    aliases = {
        "str": "string",
        "string": "string",
        "varchar": "string",
        "char": "string",
        "text": "string",
        "bool": "boolean",
        "boolean": "boolean",
        "date": "date",
        "timestamp": "timestamp",
        "timestamp_ntz": "timestamp",
        "float": "float",
        "double": "double",
        "real": "double",
        "tinyint": "int",
        "smallint": "int",
        "short": "int",
        "int": "int",
        "integer": "int",
        "int32": "int",
        "long": "long",
        "bigint": "long",
        "int64": "long",
    }
    return aliases.get(text, text)
