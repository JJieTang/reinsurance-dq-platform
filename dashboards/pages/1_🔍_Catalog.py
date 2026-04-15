from __future__ import annotations

from collections.abc import Iterable
from html import escape
from typing import Any
from urllib.parse import quote

import streamlit as st

from dashboards.api_client import (
    APIClientError,
    clear_dashboard_caches,
    get_datasets,
    search_datasets,
)
from dashboards.ui_support import render_empty_state


st.set_page_config(page_title="Catalog | Reinsurance DQ Platform", layout="wide")


def main() -> None:
    """Render the searchable catalog with client-side facets."""
    _apply_catalog_styles()
    st.title("Dataset Catalog")
    st.caption("Search across registered datasets, then narrow the results with metadata facets.")

    toolbar_left, toolbar_right = st.columns([5, 1])
    with toolbar_left:
        search_query = st.text_input(
            "Search datasets",
            placeholder="Try claims, underwriting-platform, cedent, premium...",
        ).strip()
    with toolbar_right:
        st.write("")
        if st.button("Refresh", width="stretch"):
            clear_dashboard_caches()
            st.rerun()

    try:
        with st.spinner("Loading catalog entries..."):
            all_datasets = get_datasets(limit=200)
            raw_results = (
                search_datasets(search_query, limit=50) if search_query else list(all_datasets)
            )
    except APIClientError as exc:
        st.error(str(exc))
        render_empty_state(
            "Catalog data is not reachable yet.",
            "Start the FastAPI service first so the catalog can query dataset metadata.",
        )
        st.stop()

    if not all_datasets:
        render_empty_state(
            "The catalog is still empty.",
            "Seed the metastore before using the catalog so search and facets have data to show.",
        )
        st.stop()

    selected_domains = st.sidebar.multiselect(
        "Domain",
        options=_facet_options(all_datasets, "domain"),
    )
    selected_sensitivities = st.sidebar.multiselect(
        "Sensitivity",
        options=_facet_options(all_datasets, "sensitivity"),
    )
    selected_certifications = st.sidebar.multiselect(
        "Certification",
        options=_facet_options(all_datasets, "certification"),
    )
    selected_owner_teams = st.sidebar.multiselect(
        "Owner Team",
        options=_facet_options(all_datasets, "owner_team"),
    )

    filtered_results = _filter_results(
        raw_results,
        selected_domains=selected_domains,
        selected_sensitivities=selected_sensitivities,
        selected_certifications=selected_certifications,
        selected_owner_teams=selected_owner_teams,
    )

    st.caption(
        _build_result_summary(
            total_results=len(filtered_results),
            search_query=search_query,
            active_filters=[
                *selected_domains,
                *selected_sensitivities,
                *selected_certifications,
                *selected_owner_teams,
            ],
        )
    )

    if not filtered_results:
        render_empty_state(
            "No datasets matched this search.",
            "Try clearing one facet or using a broader keyword so the catalog can widen the match.",
            tone="warning",
        )
        st.stop()

    for dataset in filtered_results:
        _render_result_card(dataset)


def _apply_catalog_styles() -> None:
    """Inject light custom styling for the catalog layout."""
    st.markdown(
        """
        <style>
        .stApp {
            background:
                radial-gradient(circle at top right, rgba(210, 233, 226, 0.85), transparent 24%),
                linear-gradient(180deg, #fbfcfe 0%, #eef4f1 100%);
        }
        .catalog-card {
            border-radius: 20px;
            padding: 1.1rem 1.2rem;
            margin-bottom: 1rem;
            background: rgba(255, 255, 255, 0.95);
            border: 1px solid rgba(31, 78, 121, 0.10);
            box-shadow: 0 12px 26px rgba(31, 78, 121, 0.08);
        }
        .catalog-card-header {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 1rem;
        }
        .catalog-title {
            margin: 0;
            color: #16324f;
            font-size: 1.15rem;
            font-weight: 800;
        }
        .catalog-subtitle {
            margin-top: 0.22rem;
            color: #5d7285;
            font-size: 0.92rem;
        }
        .catalog-description {
            margin-top: 0.85rem;
            color: #314a61;
            line-height: 1.5;
        }
        .catalog-badges {
            margin-top: 0.95rem;
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
        }
        .catalog-badge {
            display: inline-block;
            border-radius: 999px;
            padding: 0.2rem 0.65rem;
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            background: #ecf3ef;
            color: #335c4a;
        }
        .catalog-meta-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.9rem;
            margin-top: 1rem;
        }
        .catalog-meta-label {
            font-size: 0.76rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #6a7f90;
            font-weight: 700;
        }
        .catalog-meta-value {
            margin-top: 0.22rem;
            color: #16324f;
            font-size: 1rem;
            font-weight: 700;
        }
        .catalog-link {
            display: inline-block;
            margin-top: 1rem;
            font-weight: 700;
            color: #0b6e4f;
            text-decoration: none;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _facet_options(datasets: list[dict[str, Any]], field_name: str) -> list[str]:
    """Build stable sorted facet options from the full dataset inventory."""
    values = {
        str(dataset[field_name])
        for dataset in datasets
        if dataset.get(field_name) not in (None, "")
    }
    return sorted(values)


def _filter_results(
    results: list[dict[str, Any]],
    *,
    selected_domains: list[str],
    selected_sensitivities: list[str],
    selected_certifications: list[str],
    selected_owner_teams: list[str],
) -> list[dict[str, Any]]:
    """Apply client-side sidebar filters to the search results."""
    filtered = []
    for dataset in results:
        if selected_domains and str(dataset["domain"]) not in selected_domains:
            continue
        if selected_sensitivities and str(dataset["sensitivity"]) not in selected_sensitivities:
            continue
        if selected_certifications and str(dataset["certification"]) not in selected_certifications:
            continue
        if selected_owner_teams and str(dataset["owner_team"]) not in selected_owner_teams:
            continue
        filtered.append(dataset)
    return filtered


def _build_result_summary(
    *,
    total_results: int,
    search_query: str,
    active_filters: Iterable[str],
) -> str:
    """Describe the current search state in one short line."""
    filter_count = sum(1 for value in active_filters if value)
    if search_query and filter_count:
        return (
            f"{total_results} dataset(s) matched “{search_query}” after applying "
            f"{filter_count} active filter(s)."
        )
    if search_query:
        return f"{total_results} dataset(s) matched “{search_query}”."
    if filter_count:
        return f"{total_results} dataset(s) matched the active facets."
    return f"Showing all {total_results} registered dataset(s)."


def _render_result_card(dataset: dict[str, Any]) -> None:
    """Render one dataset search result as a metadata-rich card."""
    dataset_id = str(dataset["dataset_id"])
    dataset_link = f"./Dataset?dataset_id={quote(dataset_id)}"
    description = str(dataset.get("description") or "No description provided yet.")

    st.markdown(
        f"""
        <div class="catalog-card">
            <div class="catalog-card-header">
                <div>
                    <p class="catalog-title">{escape(str(dataset["dataset_name"]))}</p>
                    <div class="catalog-subtitle">
                        {escape(dataset_id)} · {escape(str(dataset["domain"]))}
                    </div>
                </div>
                <div class="catalog-badges">
                    <span class="catalog-badge">{escape(str(dataset["certification"]))}</span>
                    <span class="catalog-badge">{escape(str(dataset["sensitivity"]))}</span>
                </div>
            </div>
            <div class="catalog-description">{escape(description)}</div>
            <div class="catalog-meta-grid">
                <div>
                    <div class="catalog-meta-label">Owner Team</div>
                    <div class="catalog-meta-value">{escape(str(dataset["owner_team"]))}</div>
                </div>
                <div>
                    <div class="catalog-meta-label">Business Owner</div>
                    <div class="catalog-meta-value">{escape(str(dataset["business_owner"]))}</div>
                </div>
                <div>
                    <div class="catalog-meta-label">Tier</div>
                    <div class="catalog-meta-value">{escape(str(dataset["tier"]))}</div>
                </div>
                <div>
                    <div class="catalog-meta-label">Open Incidents</div>
                    <div class="catalog-meta-value">{escape(str(dataset["open_incident_count"]))}</div>
                </div>
            </div>
            <a class="catalog-link" href="{dataset_link}" target="_self">
                Open Dataset Page
            </a>
        </div>
        """,
        unsafe_allow_html=True,
    )


main()
