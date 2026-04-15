from __future__ import annotations

from fastapi import Request

from src.metastore import Metastore


def get_metastore(request: Request) -> Metastore:
    """Return the shared metastore instance attached to the FastAPI app."""
    return request.app.state.metastore

