from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


RuleType = Literal[
    "schema_contract",
    "completeness",
    "uniqueness",
    "range",
    "enum",
    "regex",
    "date_consistency",
    "referential_integrity",
    "freshness",
    "volume",
]
Severity = Literal["critical", "warning", "info"]


class SLOConfig(BaseModel):
    """Service-level objective attached to a DQ rule."""

    model_config = ConfigDict(extra="forbid")

    target_pass_rate: float = Field(ge=0.0, le=1.0)
    window_days: int = Field(gt=0)


class ReferenceContract(BaseModel):
    """Cross-dataset reference used by referential integrity rules."""

    model_config = ConfigDict(extra="forbid")

    dataset: str = Field(min_length=1)
    column: str = Field(min_length=1)


class SchemaContract(BaseModel):
    """Declared column shape for a dataset."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    dtype: str = Field(min_length=1)
    required: bool = False
    glossary_term: str | None = None
    description: str | None = None


class RuleContract(BaseModel):
    """Validation rule declared in a dataset contract."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    type: RuleType
    column: str | None = None
    start_column: str | None = None
    end_column: str | None = None
    severity: Severity
    owner: str = Field(min_length=1)
    description: str
    blocking: bool = False
    quarantine: bool = False
    slo: SLOConfig
    max_null_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    allowed_values: list[str] | None = None
    pattern: str | None = None
    min_value: float | None = None
    max_value: float | None = None
    references: ReferenceContract | None = None
    baseline: str | None = None
    tolerance_sigma: float | None = Field(default=None, gt=0)
    max_age_hours: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_rule_shape(self) -> "RuleContract":
        """Ensure each rule type declares the fields it depends on."""
        if self.type in {"completeness", "uniqueness", "enum", "regex", "freshness"}:
            _require(self.column, "column", self.type)
        if self.type == "completeness":
            _require(self.max_null_rate is not None, "max_null_rate", self.type)
        if self.type == "enum":
            _require(self.allowed_values, "allowed_values", self.type)
        if self.type == "regex":
            _require(self.pattern, "pattern", self.type)
        if self.type == "range":
            _require(self.column, "column", self.type)
            _require(
                self.min_value is not None or self.max_value is not None,
                "min_value or max_value",
                self.type,
            )
        if self.type == "date_consistency":
            _require(self.start_column, "start_column", self.type)
            _require(self.end_column, "end_column", self.type)
        if self.type == "referential_integrity":
            _require(self.column, "column", self.type)
            _require(self.references is not None, "references", self.type)
        if self.type == "freshness":
            _require(self.max_age_hours is not None, "max_age_hours", self.type)
        if self.type == "volume":
            _require(self.baseline, "baseline", self.type)
            _require(self.tolerance_sigma is not None, "tolerance_sigma", self.type)
        return self


class DatasetDefinition(BaseModel):
    """Business metadata for a dataset."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    tier: int = Field(gt=0)
    sensitivity: str = Field(min_length=1)
    owner_team: str = Field(min_length=1)
    business_owner: str = Field(min_length=1)
    data_steward: str = Field(min_length=1)
    sla_freshness_hours: int = Field(gt=0)
    description: str


class DatasetContract(BaseModel):
    """Top-level YAML contract for one dataset."""

    model_config = ConfigDict(extra="forbid")

    dataset: DatasetDefinition
    schema_contract: list[SchemaContract] = Field(min_length=1)
    rules: list[RuleContract] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_uniqueness(self) -> "DatasetContract":
        """Protect against duplicate rule ids or duplicate column declarations."""
        _assert_unique(
            [column.name for column in self.schema_contract],
            "schema_contract column names",
        )
        _assert_unique([rule.id for rule in self.rules], "rule ids")
        return self


def _require(value: object, field_name: str, rule_type: str) -> None:
    if not value:
        raise ValueError(f"rule type '{rule_type}' requires '{field_name}'")


def _assert_unique(values: list[str], label: str) -> None:
    duplicates = sorted({value for value in values if values.count(value) > 1})
    if duplicates:
        duplicate_text = ", ".join(duplicates)
        raise ValueError(f"duplicate {label}: {duplicate_text}")
