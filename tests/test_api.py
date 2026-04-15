from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import create_app
from src.metastore import Metastore


def test_health_endpoint_returns_ok(tmp_path) -> None:
    app = create_app(store=Metastore(tmp_path / "metastore.duckdb"))

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_docs_endpoint_is_available(tmp_path) -> None:
    app = create_app(store=Metastore(tmp_path / "metastore.duckdb"))

    with TestClient(app) as client:
        response = client.get("/docs")

    assert response.status_code == 200
    assert "Swagger UI" in response.text


def test_openapi_lists_day6_tag_groups(tmp_path) -> None:
    app = create_app(store=Metastore(tmp_path / "metastore.duckdb"))

    with TestClient(app) as client:
        response = client.get("/openapi.json")

    assert response.status_code == 200
    payload = response.json()
    tag_names = {tag["name"] for tag in payload["tags"]}
    assert {
        "system",
        "datasets",
        "incidents",
        "glossary",
        "lineage",
        "search",
    }.issubset(tag_names)


def test_create_app_keeps_injected_metastore_instance(tmp_path) -> None:
    store = Metastore(tmp_path / "metastore.duckdb")
    app = create_app(store=store)

    assert app.state.metastore is store
