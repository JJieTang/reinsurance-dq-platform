from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from api.dependencies import get_metastore
from api.models import (
    DatasetCheckResponse,
    DatasetDetailResponse,
    DatasetRunResponse,
    DatasetSummaryResponse,
    DatasetTrendResponse,
    GlossaryTermResponse,
    HealthResponse,
    IncidentResponse,
    IncidentStatusFilter,
    IncidentUpdateRequest,
    LineageEdgeResponse,
    LineageNodeResponse,
    LineageResponse,
    QuarantineRowResponse,
    RuleTrendPointResponse,
    RuleTrendSeriesResponse,
)
from src.metastore import Metastore

API_TAGS_METADATA = [
    {"name": "system", "description": "Service health and API metadata."},
    {"name": "datasets", "description": "Dataset catalog, schema, runs, checks, and trends."},
    {"name": "incidents", "description": "Incident triage and lifecycle operations."},
    {"name": "glossary", "description": "Business terms and semantic definitions."},
    {"name": "lineage", "description": "Lineage nodes and edges for upstream/downstream views."},
    {"name": "search", "description": "Full-text search across registered datasets."},
]

LOCAL_DEV_CORS_ORIGINS = [
    "http://localhost:8501",
    "http://127.0.0.1:8501",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Close the shared DuckDB connection when the API shuts down."""
    try:
        yield
    finally:
        store = getattr(app.state, "metastore", None)
        if isinstance(store, Metastore):
            store.close()


def create_app(store: Metastore | None = None) -> FastAPI:
    """Build the FastAPI application with shared metadata and dependencies."""
    app = FastAPI(
        title="Reinsurance DQ Platform",
        version="0.6.0",
        description=(
            "Service layer for the reinsurance data quality and catalog platform. "
            "This API exposes dataset metadata, run history, incidents, lineage, and "
            "search endpoints backed by the DuckDB metastore."
        ),
        openapi_tags=API_TAGS_METADATA,
        lifespan=lifespan,
    )
    app.state.metastore = store or Metastore()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=LOCAL_DEV_CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        """Return a minimal health signal so clients can verify the API is up."""
        return HealthResponse(status="ok")

    @app.get("/datasets", response_model=list[DatasetSummaryResponse], tags=["datasets"])
    def list_datasets(
        limit: int = Query(default=100, ge=1, le=500),
        metastore: Metastore = Depends(get_metastore),
    ) -> list[DatasetSummaryResponse]:
        """List all datasets with summary metadata for the catalog page."""
        return [
            DatasetSummaryResponse.model_validate(record)
            for record in metastore.list_datasets(limit=limit)
        ]

    @app.get("/datasets/{dataset_id}", response_model=DatasetDetailResponse, tags=["datasets"])
    def get_dataset(
        dataset_id: str,
        metastore: Metastore = Depends(get_metastore),
    ) -> DatasetDetailResponse:
        """Return one dataset and its column metadata."""
        dataset = _get_dataset_summary_or_404(metastore, dataset_id)
        dataset["columns"] = metastore.get_dataset_columns(dataset_id)
        return DatasetDetailResponse.model_validate(dataset)

    @app.get(
        "/datasets/{dataset_id}/runs",
        response_model=list[DatasetRunResponse],
        tags=["datasets"],
    )
    def list_dataset_runs(
        dataset_id: str,
        limit: int = Query(default=10, ge=1, le=100),
        metastore: Metastore = Depends(get_metastore),
    ) -> list[DatasetRunResponse]:
        """Return recent runs for one dataset."""
        _get_dataset_summary_or_404(metastore, dataset_id)
        return [
            DatasetRunResponse.model_validate(record)
            for record in metastore.list_dataset_runs(dataset_id=dataset_id, limit=limit)
        ]

    @app.get(
        "/datasets/{dataset_id}/checks",
        response_model=list[DatasetCheckResponse],
        tags=["datasets"],
    )
    def list_dataset_checks(
        dataset_id: str,
        run_id: str = Query(..., min_length=1),
        metastore: Metastore = Depends(get_metastore),
    ) -> list[DatasetCheckResponse]:
        """Return all check results for one dataset run."""
        _get_dataset_summary_or_404(metastore, dataset_id)
        run = metastore.get_run_record(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' was not found.")
        if run["dataset_id"] != dataset_id:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Run '{run_id}' belongs to dataset '{run['dataset_id']}', "
                    f"not '{dataset_id}'."
                ),
            )
        checks = metastore.list_dataset_checks(dataset_id=dataset_id, run_id=run_id)
        return [DatasetCheckResponse.model_validate(record) for record in checks]

    @app.get(
        "/datasets/{dataset_id}/trend",
        response_model=DatasetTrendResponse,
        tags=["datasets"],
    )
    def get_dataset_trend(
        dataset_id: str,
        days: int = Query(default=30, ge=1, le=365),
        metastore: Metastore = Depends(get_metastore),
    ) -> DatasetTrendResponse:
        """Return daily pass-rate trends grouped by rule for one dataset."""
        _get_dataset_summary_or_404(metastore, dataset_id)
        trend_rows = metastore.list_dataset_rule_trends(dataset_id=dataset_id, days=days)
        series_by_rule: dict[str, RuleTrendSeriesResponse] = {}
        for row in trend_rows:
            rule_id = row["rule_id"]
            if rule_id not in series_by_rule:
                series_by_rule[rule_id] = RuleTrendSeriesResponse(
                    rule_id=rule_id,
                    rule_name=row["rule_name"],
                )
            series_by_rule[rule_id].points.append(
                RuleTrendPointResponse(
                    business_date=row["business_date"],
                    pass_rate=row["pass_rate"],
                    checks_evaluated=row["checks_evaluated"],
                )
            )

        return DatasetTrendResponse(
            dataset_id=dataset_id,
            days=days,
            series=list(series_by_rule.values()),
        )

    @app.get(
        "/datasets/{dataset_id}/quarantine",
        response_model=list[QuarantineRowResponse],
        tags=["datasets"],
    )
    def get_dataset_quarantine(
        dataset_id: str,
        limit: int = Query(default=50, ge=1, le=200),
        metastore: Metastore = Depends(get_metastore),
    ) -> list[QuarantineRowResponse]:
        """Return recent quarantined row samples for one dataset."""
        _get_dataset_summary_or_404(metastore, dataset_id)
        return [
            QuarantineRowResponse.model_validate(record)
            for record in metastore.list_quarantine_rows(dataset_id=dataset_id, limit=limit)
        ]

    @app.get("/incidents", response_model=list[IncidentResponse], tags=["incidents"])
    def list_incidents(
        status: IncidentStatusFilter = Query(default="open"),
        dataset_id: str | None = Query(default=None),
        severity: str | None = Query(default=None),
        owner_team: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        metastore: Metastore = Depends(get_metastore),
    ) -> list[IncidentResponse]:
        """List incidents with lightweight filters for operational triage."""
        status_filter = None if status == "all" else status
        return [
            IncidentResponse.model_validate(record)
            for record in metastore.list_incidents(
                status=status_filter,
                dataset_id=dataset_id,
                severity=severity,
                owner_team=owner_team,
                limit=limit,
            )
        ]

    @app.patch(
        "/incidents/{incident_id}",
        response_model=IncidentResponse,
        tags=["incidents"],
    )
    def update_incident(
        incident_id: str,
        payload: IncidentUpdateRequest,
        metastore: Metastore = Depends(get_metastore),
    ) -> IncidentResponse:
        """Update current-state triage fields; note history is future work for the prototype."""
        updated_incident = metastore.update_incident(
            incident_id=incident_id,
            status=payload.status,
            assigned_to=payload.assigned_to,
            notes=payload.notes,
        )
        if updated_incident is None:
            raise HTTPException(
                status_code=404,
                detail=f"Incident '{incident_id}' was not found.",
            )
        return IncidentResponse.model_validate(updated_incident)

    @app.get("/glossary", response_model=list[GlossaryTermResponse], tags=["glossary"])
    def list_glossary_terms(
        limit: int = Query(default=100, ge=1, le=500),
        metastore: Metastore = Depends(get_metastore),
    ) -> list[GlossaryTermResponse]:
        """Return all glossary terms for business metadata exploration."""
        return [
            GlossaryTermResponse.model_validate(record)
            for record in metastore.list_glossary_terms(limit=limit)
        ]

    @app.get(
        "/glossary/{term_id}",
        response_model=GlossaryTermResponse,
        tags=["glossary"],
    )
    def get_glossary_term(
        term_id: str,
        metastore: Metastore = Depends(get_metastore),
    ) -> GlossaryTermResponse:
        """Return one glossary term and all dataset-column usages."""
        term = metastore.get_glossary_term(term_id)
        if term is None:
            raise HTTPException(
                status_code=404,
                detail=f"Glossary term '{term_id}' was not found.",
            )
        return GlossaryTermResponse.model_validate(term)

    @app.get("/lineage", response_model=LineageResponse, tags=["lineage"])
    def get_lineage(
        metastore: Metastore = Depends(get_metastore),
    ) -> LineageResponse:
        """Return the lineage graph as nodes plus edges."""
        graph = metastore.get_lineage_graph()
        return LineageResponse(
            nodes=[
                LineageNodeResponse.model_validate(node)
                for node in graph["nodes"]
            ],
            edges=[
                LineageEdgeResponse.model_validate(edge)
                for edge in graph["edges"]
            ],
        )

    @app.get("/search", response_model=list[DatasetSummaryResponse], tags=["search"])
    def search_datasets(
        q: str = Query(..., min_length=1),
        limit: int = Query(default=20, ge=1, le=100),
        metastore: Metastore = Depends(get_metastore),
    ) -> list[DatasetSummaryResponse]:
        """Search datasets using denormalized metadata text ordered by an internal relevance score."""
        return [
            DatasetSummaryResponse.model_validate(record)
            for record in metastore.search_datasets(query=q, limit=limit)
        ]

    return app


app = create_app()


def _get_dataset_summary_or_404(
    metastore: Metastore,
    dataset_id: str,
) -> dict[str, object]:
    dataset = metastore.get_dataset_summary_record(dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' was not found.")
    return dataset
