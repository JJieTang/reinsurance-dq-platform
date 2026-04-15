from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Simple health payload used by smoke tests and deployment checks."""

    status: str


class DatasetSummaryResponse(BaseModel):
    """Compact dataset record used by the catalog list view."""

    dataset_id: str
    dataset_name: str
    domain: str
    tier: int
    sensitivity: str
    owner_team: str
    business_owner: str
    data_steward: str
    sla_freshness_hours: int
    description: str | None = None
    source_path: str | None = None
    current_schema_hash: str | None = None
    certification: str
    glossary_coverage: float
    open_incident_count: int


class DatasetColumnResponse(BaseModel):
    """Column-level metadata and profile stats for one dataset column."""

    column_name: str
    ordinal_position: int | None = None
    data_type: str
    is_required: bool
    glossary_term_id: str | None = None
    description: str | None = None
    last_profiled_run_id: str | None = None
    null_rate: float | None = None
    distinct_count: int | None = None
    sample_values: list[str] = Field(default_factory=list)
    pii_flag: bool
    updated_at: datetime


class DatasetDetailResponse(BaseModel):
    """Full dataset metadata returned by the dataset detail endpoint."""

    dataset_id: str
    dataset_name: str
    domain: str
    tier: int
    sensitivity: str
    owner_team: str
    business_owner: str
    data_steward: str
    sla_freshness_hours: int
    description: str | None = None
    source_path: str | None = None
    current_schema_hash: str | None = None
    certification: str
    glossary_coverage: float
    open_incident_count: int
    columns: list[DatasetColumnResponse] = Field(default_factory=list)


class DatasetRunResponse(BaseModel):
    """Recent pipeline execution metadata for one dataset."""

    run_id: str
    business_date: date
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    row_count: int | None = None
    schema_hash: str | None = None
    pass_rate: float | None = None
    error_message: str | None = None


class DatasetCheckResponse(BaseModel):
    """One DQ rule result for a specific dataset run."""

    rule_id: str
    rule_name: str | None = None
    rule_type: str
    severity: str
    column_ref: str | None = None
    passed: bool
    records_checked: int
    records_failed: int
    failure_rate: float | None = None
    threshold: str | None = None
    details: str | None = None
    checked_at: datetime
    business_date: date


class RuleTrendPointResponse(BaseModel):
    """Daily trend point for one rule."""

    business_date: date
    pass_rate: float
    checks_evaluated: int


class RuleTrendSeriesResponse(BaseModel):
    """Time series for a single DQ rule."""

    rule_id: str
    rule_name: str
    points: list[RuleTrendPointResponse] = Field(default_factory=list)


class DatasetTrendResponse(BaseModel):
    """Trend payload used by charts in the dataset quality page."""

    dataset_id: str
    days: int
    series: list[RuleTrendSeriesResponse] = Field(default_factory=list)


class QuarantineRowResponse(BaseModel):
    """One quarantined row captured for a failed rule."""

    quarantine_id: str
    run_id: str
    dataset_id: str
    rule_id: str
    business_date: date
    captured_at: datetime
    row_payload: dict[str, object] = Field(default_factory=dict)


IncidentStatus = Literal["open", "acknowledged", "resolved"]
IncidentStatusFilter = Literal["open", "acknowledged", "resolved", "all"]


class IncidentResponse(BaseModel):
    """Incident payload used by incident workspaces and edit flows."""

    incident_id: str
    dataset_id: str
    rule_id: str
    status: IncidentStatus
    severity: str
    title: str
    description: str | None = None
    assigned_team: str | None = None
    assigned_to: str | None = None
    notes: str | None = None
    first_seen_run_id: str
    last_seen_run_id: str
    opened_at: date
    last_seen_date: date
    resolved_at: date | None = None
    updated_at: datetime


class IncidentUpdateRequest(BaseModel):
    """Partial update payload for triaging one incident."""

    status: IncidentStatus | None = None
    assigned_to: str | None = None
    notes: str | None = None


class GlossaryUsageResponse(BaseModel):
    """One dataset-column location where a business term is used."""

    dataset: str
    column: str


class GlossaryTermResponse(BaseModel):
    """Glossary term payload for list and detail views."""

    term_id: str
    term_name: str
    domain: str
    definition: str
    owner: str
    used_in: list[GlossaryUsageResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class LineageNodeResponse(BaseModel):
    """One lineage graph node."""

    node_id: str
    label: str
    layer: str
    dataset_id: str | None = None


class LineageEdgeResponse(BaseModel):
    """One lineage graph edge."""

    edge_id: str
    from_node_id: str
    to_node_id: str
    transformation: str | None = None


class LineageResponse(BaseModel):
    """Lineage graph payload returned to the UI."""

    nodes: list[LineageNodeResponse] = Field(default_factory=list)
    edges: list[LineageEdgeResponse] = Field(default_factory=list)
