from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from src.contracts.models import DatasetContract, RuleContract, SchemaContract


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

    def __init__(self) -> None:
        self._handlers = {
            "schema_contract": self._check_schema_contract,
            "completeness": self._check_completeness,
            "uniqueness": self._check_uniqueness,
            "range": self._check_not_implemented,
            "enum": self._check_not_implemented,
            "regex": self._check_not_implemented,
            "date_consistency": self._check_not_implemented,
            "referential_integrity": self._check_not_implemented,
            "freshness": self._check_not_implemented,
            "volume": self._check_not_implemented,
        }

    def run(
        self,
        df: DataFrame,
        contract: DatasetContract,
        business_date: date,
        related_datasets: dict[str, DataFrame] | None = None,
    ) -> list[DQResult]:
        """Evaluate every rule declared in the contract for one business date."""
        context = related_datasets or {}
        results: list[DQResult] = []

        for rule in contract.rules:
            handler = self._handlers.get(rule.type)
            if handler is None:
                raise ValueError(f"Unsupported rule type: {rule.type}")
            results.append(handler(df, contract, rule, business_date, context))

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
            if column.name in actual_columns and actual_columns[column.name] != column.dtype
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
        duplicate_summary = duplicate_groups.select(
            F.count(F.lit(1)).alias("duplicate_keys"),
            F.sum(F.col("count")).alias("records_failed"),
        ).collect()[0]
        duplicate_keys = int(duplicate_summary["duplicate_keys"])
        records_failed = int(duplicate_summary["records_failed"] or 0)
        sample_duplicates = [
            row[column_name]
            for row in duplicate_groups.orderBy(F.col("count").desc(), F.col(column_name)).limit(5).collect()
        ]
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

    def _check_not_implemented(
        self,
        df: DataFrame,
        contract: DatasetContract,
        rule: RuleContract,
        business_date: date,
        related_datasets: dict[str, DataFrame],
    ) -> DQResult:
        del df, contract, business_date, related_datasets
        raise NotImplementedError(f"Rule type '{rule.type}' is scaffolded but not implemented yet.")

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


def expected_schema(contract: DatasetContract) -> list[tuple[str, str]]:
    """Expose the declared schema shape for profiler/pipeline code."""
    return [(column.name, column.dtype) for column in contract.schema_contract]


def required_columns(contract: DatasetContract) -> list[SchemaContract]:
    """Return the subset of schema columns marked as required."""
    return [column for column in contract.schema_contract if column.required]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)
