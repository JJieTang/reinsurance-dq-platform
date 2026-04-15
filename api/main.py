from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.models import HealthResponse
from src.metastore import Metastore

API_TAGS_METADATA = [
    {"name": "system", "description": "Service health and API metadata."},
    {"name": "datasets", "description": "Dataset catalog, schema, runs, checks, and trends."},
    {"name": "incidents", "description": "Incident triage and lifecycle operations."},
    {"name": "glossary", "description": "Business terms and semantic definitions."},
    {"name": "lineage", "description": "Lineage nodes and edges for upstream/downstream views."},
    {"name": "search", "description": "Full-text search across registered datasets."},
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

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        """Return a minimal health signal so clients can verify the API is up."""
        return HealthResponse(status="ok")

    return app


app = create_app()

