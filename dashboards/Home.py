from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from html import escape
from typing import Any

import streamlit as st

from dashboards.api_client import (
    APIClientError,
    clear_dashboard_caches,
    get_dataset_runs,
    get_datasets,
    get_incidents,
)
from dashboards.ui_support import (
    CERTIFICATION_COLORS,
    compute_30d_slo,
    render_empty_state,
    render_page_header,
)

DOMAIN_ORDER = {
    "underwriting": 0,
    "claims": 1,
}


st.set_page_config(page_title="Home | Reinsurance DQ Platform", layout="wide")


def main() -> None:
    """Render the homepage summary for platform health and dataset ownership."""
    _apply_home_styles()
    _toolbar_left, should_refresh = render_page_header(
        "Reinsurance DQ Platform",
        "Operational snapshot across data quality, incidents, and certification signals."
    )
    if should_refresh:
        clear_dashboard_caches()
        st.rerun()

    try:
        with st.spinner("Loading platform health from the API..."):
            datasets = get_datasets(limit=200)
            open_incidents = get_incidents(status="open", limit=500)
            runs_by_dataset = {
                dataset["dataset_id"]: get_dataset_runs(dataset["dataset_id"], limit=30)
                for dataset in datasets
            }
    except APIClientError as exc:
        st.error(str(exc))
        render_empty_state(
            "Homepage data is not available yet.",
            "Start the FastAPI service and make sure the metastore has been seeded before "
            "opening the operational snapshot.",
        )
        st.stop()

    if not datasets:
        render_empty_state(
            "No datasets are registered yet.",
            "Run the seed and backfill flow first so the homepage has inventory, runs, and "
            "incident counts to summarize.",
        )
        st.stop()

    anchor_business_date = _compute_anchor_business_date(runs_by_dataset)
    stale_dataset_count = sum(
        1
        for dataset in datasets
        if _is_stale_dataset(
            dataset,
            runs_by_dataset.get(dataset["dataset_id"], []),
            anchor_business_date,
        )
    )
    volume_anomaly_count = sum(
        1 for incident in open_incidents if str(incident["rule_id"]).startswith("volume.")
    )
    schema_drift_count = sum(
        1
        for incident in open_incidents
        if _is_schema_related_incident(incident)
    )

    metric_columns = st.columns(3)
    with metric_columns[0]:
        _render_pillar_card(
            title="Stale Datasets",
            value=stale_dataset_count,
            description=(
                "Datasets lagging behind the newest business date in the metastore."
            ),
        )
    with metric_columns[1]:
        _render_pillar_card(
            title="Volume Anomalies",
            value=volume_anomaly_count,
            description="Open incidents caused by row-count checks falling outside baseline.",
        )
    with metric_columns[2]:
        _render_pillar_card(
            title="Schema Drifts",
            value=schema_drift_count,
            description="Open incidents triggered by schema hash changes between runs.",
        )

    if anchor_business_date is not None:
        st.caption(f"Freshness anchor date: {anchor_business_date.isoformat()}")

    st.markdown("### Dataset Health")
    grouped_datasets = _group_datasets_by_domain(datasets)
    for domain, domain_datasets in grouped_datasets.items():
        st.markdown(f"#### {domain}")
        domain_columns = st.columns(2)
        for index, dataset in enumerate(domain_datasets):
            runs = runs_by_dataset.get(dataset["dataset_id"], [])
            latest_run = runs[0] if runs else None
            with domain_columns[index % len(domain_columns)]:
                _render_dataset_card(
                    dataset=dataset,
                    latest_run=latest_run,
                    slo_30d=compute_30d_slo(runs),
                )


def _apply_home_styles() -> None:
    """Inject the small visual layer used by the homepage cards."""
    st.markdown(
        """
        <style>
        .stApp {
            background:
                radial-gradient(circle at top left, rgba(226, 236, 255, 0.9), transparent 28%),
                linear-gradient(180deg, #f6f8fc 0%, #eef3f7 100%);
        }
        .pillar-card {
            border-radius: 20px;
            padding: 1.1rem 1.2rem;
            background: rgba(255, 255, 255, 0.92);
            border: 1px solid rgba(37, 63, 99, 0.12);
            box-shadow: 0 12px 28px rgba(37, 63, 99, 0.08);
            min-height: 148px;
        }
        .pillar-label {
            font-size: 0.88rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: #355070;
        }
        .pillar-value {
            margin-top: 0.5rem;
            font-size: 2.3rem;
            font-weight: 800;
            color: #102a43;
        }
        .pillar-description {
            margin-top: 0.6rem;
            color: #52667a;
            line-height: 1.45;
            font-size: 0.95rem;
        }
        .dataset-card {
            border-radius: 20px;
            padding: 1.1rem 1.2rem;
            margin-bottom: 1rem;
            background: rgba(255, 255, 255, 0.94);
            border: 1px solid rgba(37, 63, 99, 0.12);
            box-shadow: 0 10px 24px rgba(37, 63, 99, 0.07);
        }
        .dataset-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 1rem;
        }
        .dataset-title {
            margin: 0;
            font-size: 1.1rem;
            font-weight: 700;
            color: #102a43;
        }
        .dataset-id {
            margin-top: 0.2rem;
            color: #52667a;
            font-size: 0.92rem;
        }
        .badge {
            display: inline-block;
            border-radius: 999px;
            padding: 0.25rem 0.7rem;
            font-size: 0.8rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            background: #eef3f7;
        }
        .dataset-grid {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 0.8rem 1rem;
            margin-top: 0.9rem;
        }
        .dataset-metric-label {
            font-size: 0.8rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #6b7c93;
            font-weight: 700;
        }
        .dataset-metric-value {
            margin-top: 0.2rem;
            color: #102a43;
            font-size: 1.05rem;
            font-weight: 700;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _is_schema_related_incident(incident: dict[str, Any]) -> bool:
    """Return whether an incident should contribute to the schema drift pillar."""
    rule_id = str(incident.get("rule_id") or "").lower()
    title = str(incident.get("title") or "").lower()
    description = str(incident.get("description") or "").lower()
    return (
        rule_id.startswith("system.schema_drift")
        or rule_id.startswith("schema_drift.")
        or rule_id.startswith("schema_contract.")
        or "schema drift" in title
        or "schema" in title
        or "schema" in description
    )


def _render_pillar_card(title: str, value: int, description: str) -> None:
    """Render one top-level observability card."""
    st.markdown(
        f"""
        <div class="pillar-card">
            <div class="pillar-label">{escape(title)}</div>
            <div class="pillar-value">{value}</div>
            <div class="pillar-description">{escape(description)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_dataset_card(
    *,
    dataset: dict[str, Any],
    latest_run: dict[str, Any] | None,
    slo_30d: float | None,
) -> None:
    """Render one dataset summary card inside its domain section."""
    certification = str(dataset["certification"]).lower()
    badge_color = CERTIFICATION_COLORS.get(certification, "#51606f")
    slo_text = "No successful runs yet" if slo_30d is None else f"{slo_30d * 100:.1f}%"
    latest_run_text = "No runs yet"
    if latest_run is not None:
        latest_run_text = f"{latest_run['business_date']} · {latest_run['status']}"

    st.markdown(
        f"""
        <div class="dataset-card">
            <div class="dataset-header">
                <div>
                    <p class="dataset-title">{escape(str(dataset['dataset_name']))}</p>
                    <div class="dataset-id">{escape(str(dataset['dataset_id']))}</div>
                </div>
                <span class="badge" style="color: {badge_color};">{escape(certification)}</span>
            </div>
            <div class="dataset-grid">
                <div>
                    <div class="dataset-metric-label">30d SLO</div>
                    <div class="dataset-metric-value">{escape(slo_text)}</div>
                </div>
                <div>
                    <div class="dataset-metric-label">Open Incidents</div>
                    <div class="dataset-metric-value">{dataset['open_incident_count']}</div>
                </div>
                <div>
                    <div class="dataset-metric-label">Owner Team</div>
                    <div class="dataset-metric-value">{escape(str(dataset['owner_team']))}</div>
                </div>
                <div>
                    <div class="dataset-metric-label">Latest Run</div>
                    <div class="dataset-metric-value">{escape(latest_run_text)}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _group_datasets_by_domain(datasets: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group datasets under title-cased domain headers with a stable sort order."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for dataset in datasets:
        grouped[_display_domain_name(str(dataset["domain"]))].append(dataset)

    return {
        domain: grouped[domain]
        for domain in sorted(
            grouped,
            key=lambda value: (DOMAIN_ORDER.get(value.lower(), 99), value),
        )
    }


def _display_domain_name(domain: str) -> str:
    """Map stored domain codes to friendlier section titles."""
    parts = domain.replace("_", " ").split()
    return " ".join(part.capitalize() for part in parts)


def _compute_anchor_business_date(runs_by_dataset: dict[str, list[dict[str, Any]]]) -> date | None:
    """Use the newest business date as the freshness anchor for the demo backfill."""
    latest_dates: list[date] = []
    for runs in runs_by_dataset.values():
        if not runs:
            continue
        latest_dates.append(date.fromisoformat(str(runs[0]["business_date"])))
    if not latest_dates:
        return None
    return max(latest_dates)


def _is_stale_dataset(
    dataset: dict[str, Any],
    runs: list[dict[str, Any]],
    anchor_business_date: date | None,
) -> bool:
    """Flag datasets that are behind the current anchor date by more than their SLA."""
    if not runs or anchor_business_date is None:
        return True

    latest_business_date = date.fromisoformat(str(runs[0]["business_date"]))
    freshness_lag = anchor_business_date - latest_business_date
    allowed_lag = timedelta(hours=int(dataset["sla_freshness_hours"]))
    return freshness_lag > allowed_lag


main()
