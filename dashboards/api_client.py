from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

DEFAULT_API_BASE_URL = "http://127.0.0.1:8000"


class APIClientError(RuntimeError):
    """Raised when the Streamlit UI cannot read a JSON payload from the API."""


def get_api_base_url() -> str:
    """Resolve the backend base URL from Streamlit secrets or the local dev default."""
    env_url = os.getenv("INSURANCE_DQ_API_URL")
    if env_url:
        return env_url.rstrip("/")

    try:
        configured_url = st.secrets["api_base_url"]
    except (KeyError, FileNotFoundError, StreamlitSecretNotFoundError):
        configured_url = None

    if configured_url:
        return str(configured_url).rstrip("/")
    return DEFAULT_API_BASE_URL


@st.cache_data(ttl=30, show_spinner=False)
def get_datasets(limit: int = 100) -> list[dict[str, Any]]:
    """Return dataset summary rows for catalog and homepage views."""
    payload = _get_json("/datasets", {"limit": limit})
    return _expect_list(payload, "datasets")


@st.cache_data(ttl=30, show_spinner=False)
def get_dataset_runs(dataset_id: str, limit: int = 30) -> list[dict[str, Any]]:
    """Return recent runs for a dataset so pages can render freshness and SLO widgets."""
    payload = _get_json(f"/datasets/{dataset_id}/runs", {"limit": limit})
    return _expect_list(payload, f"runs for dataset '{dataset_id}'")


@st.cache_data(ttl=30, show_spinner=False)
def get_dataset_detail(dataset_id: str) -> dict[str, Any]:
    """Return full metadata for one dataset, including profiled columns."""
    payload = _get_json(f"/datasets/{dataset_id}")
    return _expect_object(payload, f"dataset '{dataset_id}'")


@st.cache_data(ttl=30, show_spinner=False)
def get_dataset_checks(dataset_id: str, run_id: str) -> list[dict[str, Any]]:
    """Return all rule results for one dataset run."""
    payload = _get_json(
        f"/datasets/{dataset_id}/checks",
        {"run_id": run_id},
    )
    return _expect_list(payload, f"checks for dataset '{dataset_id}' and run '{run_id}'")


@st.cache_data(ttl=30, show_spinner=False)
def get_dataset_trend(dataset_id: str, days: int = 30) -> dict[str, Any]:
    """Return rule-level pass-rate trend data for one dataset."""
    payload = _get_json(f"/datasets/{dataset_id}/trend", {"days": days})
    return _expect_object(payload, f"trend for dataset '{dataset_id}'")


@st.cache_data(ttl=30, show_spinner=False)
def get_dataset_quarantine(dataset_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """Return recent quarantined row samples for one dataset."""
    payload = _get_json(f"/datasets/{dataset_id}/quarantine", {"limit": limit})
    return _expect_list(payload, f"quarantine rows for dataset '{dataset_id}'")


@st.cache_data(ttl=30, show_spinner=False)
def get_lineage_graph() -> dict[str, Any]:
    """Return the full lineage graph for lineage pages and mini previews."""
    payload = _get_json("/lineage")
    return _expect_object(payload, "lineage graph")


@st.cache_data(ttl=30, show_spinner=False)
def get_glossary(limit: int = 100) -> list[dict[str, Any]]:
    """Return glossary terms for semantic navigation pages."""
    payload = _get_json("/glossary", {"limit": limit})
    return _expect_list(payload, "glossary terms")


@st.cache_data(ttl=30, show_spinner=False)
def get_glossary_term(term_id: str) -> dict[str, Any]:
    """Return one glossary term with its dataset-column mappings."""
    payload = _get_json(f"/glossary/{term_id}")
    return _expect_object(payload, f"glossary term '{term_id}'")


@st.cache_data(ttl=30, show_spinner=False)
def search_datasets(query: str, limit: int = 20) -> list[dict[str, Any]]:
    """Return search-ranked dataset results for catalog exploration."""
    payload = _get_json("/search", {"q": query, "limit": limit})
    return _expect_list(payload, f"search results for query '{query}'")


@st.cache_data(ttl=30, show_spinner=False)
def get_incidents(
    *,
    status: str = "open",
    dataset_id: str | None = None,
    severity: str | None = None,
    owner_team: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Return incidents with optional filters for operational pages."""
    params = {
        "status": status,
        "limit": limit,
    }
    if dataset_id:
        params["dataset_id"] = dataset_id
    if severity:
        params["severity"] = severity
    if owner_team:
        params["owner_team"] = owner_team

    payload = _get_json("/incidents", params)
    return _expect_list(payload, "incidents")


def update_incident(
    incident_id: str,
    *,
    status: str | None = None,
    assigned_to: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Patch one incident and return the updated incident payload."""
    payload: dict[str, Any] = {}
    if status is not None:
        payload["status"] = status
    if assigned_to is not None:
        payload["assigned_to"] = assigned_to
    if notes is not None:
        payload["notes"] = notes

    response = _request_json(
        "PATCH",
        f"/incidents/{incident_id}",
        json_payload=payload,
    )
    return _expect_object(response, f"updated incident '{incident_id}'")


def clear_dashboard_caches() -> None:
    """Force Streamlit to refetch cached backend payloads."""
    st.cache_data.clear()


def _get_json(path: str, params: dict[str, Any] | None = None) -> Any:
    """Issue a GET request and decode the JSON response."""
    return _request_json("GET", path, params=params)


def _request_json(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_payload: dict[str, Any] | None = None,
) -> Any:
    """Issue an HTTP request and decode the JSON response."""
    query = urlencode(params or {})
    url = f"{get_api_base_url()}{path}"
    if query:
        url = f"{url}?{query}"

    request_body = None
    headers = {"Accept": "application/json"}
    if json_payload is not None:
        request_body = json.dumps(json_payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(
        url,
        data=request_body,
        headers=headers,
        method=method,
    )
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except HTTPError as exc:
        response_body = exc.read().decode("utf-8", errors="replace")
        raise APIClientError(
            f"API request failed with status {exc.code} for {path}: {response_body}"
        ) from exc
    except URLError as exc:
        raise APIClientError(
            "Could not reach the FastAPI service. Start it with "
            "`uvicorn api.main:app --reload` or set `INSURANCE_DQ_API_URL`."
        ) from exc


def _expect_list(payload: Any, resource_name: str) -> list[dict[str, Any]]:
    """Validate that an endpoint returned the list shape the UI expects."""
    if not isinstance(payload, list):
        raise APIClientError(f"Expected {resource_name} payload to be a JSON list.")
    return payload


def _expect_object(payload: Any, resource_name: str) -> dict[str, Any]:
    """Validate that an endpoint returned one JSON object."""
    if not isinstance(payload, dict):
        raise APIClientError(f"Expected {resource_name} payload to be a JSON object.")
    return payload
