from __future__ import annotations

from collections.abc import Iterable
from html import escape
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from dashboards.api_client import (
    APIClientError,
    clear_dashboard_caches,
    get_dataset_trend,
    get_datasets,
    get_incidents,
    update_incident,
)
from dashboards.ui_support import open_dataset_page, render_empty_state, render_page_header

STATUS_TABS = [
    ("open", "Open"),
    ("acknowledged", "Acknowledged"),
    ("resolved", "Resolved"),
]

SEVERITY_ORDER = {
    "critical": 0,
    "warning": 1,
    "info": 2,
}

STATUS_OPTIONS = ["open", "acknowledged", "resolved"]


st.set_page_config(page_title="Incidents | Reinsurance DQ Platform", layout="wide")


def main() -> None:
    """Render the incidents workspace with triage filters and mini trend charts."""
    _apply_incidents_styles()
    _toolbar_left, should_refresh = render_page_header(
        "Incident Workspace",
        "Review open issues, watch their trend, and capture triage notes in one place.",
    )

    try:
        with st.spinner("Loading incident workspace data..."):
            datasets = get_datasets(limit=200)
    except APIClientError as exc:
        st.error(str(exc))
        render_empty_state(
            "Incident data is not available yet.",
            "Start the FastAPI service first so the incidents workspace can load open, acknowledged, and resolved issues.",
        )
        st.stop()

    if should_refresh:
        clear_dashboard_caches()
        st.rerun()

    selected_severities = st.sidebar.multiselect(
        "Severity",
        options=_sorted_values({"critical", "warning", "info"}),
    )
    selected_dataset_ids = st.sidebar.multiselect(
        "Dataset",
        options=sorted(str(dataset["dataset_id"]) for dataset in datasets),
    )
    selected_owner_teams = st.sidebar.multiselect(
        "Owner Team",
        options=sorted(str(dataset["owner_team"]) for dataset in datasets),
    )

    status_tabs = st.tabs([label for _, label in STATUS_TABS])
    for tab, (status_value, _label) in zip(status_tabs, STATUS_TABS, strict=True):
        with tab:
            _render_status_workspace(
                status=status_value,
                selected_severities=selected_severities,
                selected_dataset_ids=selected_dataset_ids,
                selected_owner_teams=selected_owner_teams,
            )


def _apply_incidents_styles() -> None:
    """Inject a small custom visual layer for the incidents workspace."""
    st.markdown(
        """
        <style>
        .stApp {
            background:
                radial-gradient(circle at top right, rgba(255, 224, 216, 0.72), transparent 22%),
                linear-gradient(180deg, #fcfcfd 0%, #f5f7fb 100%);
        }
        .incident-card {
            border-radius: 22px;
            padding: 1rem 1.15rem;
            margin-bottom: 1rem;
            background: rgba(255, 255, 255, 0.96);
            border: 1px solid rgba(61, 82, 120, 0.10);
            box-shadow: 0 14px 30px rgba(61, 82, 120, 0.07);
        }
        .incident-title {
            margin: 0;
            font-size: 1.08rem;
            font-weight: 800;
            color: #17324d;
        }
        .incident-subtitle {
            margin-top: 0.2rem;
            color: #61768a;
            font-size: 0.92rem;
        }
        .incident-pill-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
            margin-top: 0.8rem;
        }
        .incident-pill {
            display: inline-block;
            border-radius: 999px;
            padding: 0.22rem 0.68rem;
            background: #eef3f8;
            color: #37506a;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            font-size: 0.76rem;
            font-weight: 800;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_status_workspace(
    *,
    status: str,
    selected_severities: list[str],
    selected_dataset_ids: list[str],
    selected_owner_teams: list[str],
) -> None:
    """Render one status-specific incidents tab."""
    if status == "acknowledged":
        st.caption(
            "Acknowledged incidents appear after a person manually triages an incident "
            "and changes its status from Open."
        )
    try:
        incidents = get_incidents(status=status, limit=200)
    except APIClientError as exc:
        st.error(str(exc))
        return

    filtered_incidents = _filter_incidents(
        incidents,
        selected_severities=selected_severities,
        selected_dataset_ids=selected_dataset_ids,
        selected_owner_teams=selected_owner_teams,
    )
    filtered_incidents.sort(
        key=lambda incident: (
            SEVERITY_ORDER.get(str(incident["severity"]).lower(), 99),
            str(incident["dataset_id"]),
            str(incident["title"]),
        )
    )

    st.caption(_build_workspace_summary(status=status, incident_count=len(filtered_incidents)))
    if not filtered_incidents:
        render_empty_state(
            f"No {status} incidents matched the current filters.",
            "Try clearing one filter or switching tabs if you want to widen the incident view.",
            tone="warning" if any([selected_severities, selected_dataset_ids, selected_owner_teams]) else "success",
        )
        return

    trend_cache: dict[str, dict[str, Any]] = {}
    for incident in filtered_incidents:
        dataset_id = str(incident["dataset_id"])
        if dataset_id not in trend_cache:
            try:
                trend_cache[dataset_id] = get_dataset_trend(dataset_id, days=10)
            except APIClientError:
                trend_cache[dataset_id] = {"series": []}

        _render_incident_card(
            incident=incident,
            dataset_trend=trend_cache[dataset_id],
        )


def _render_incident_card(incident: dict[str, Any], dataset_trend: dict[str, Any]) -> None:
    """Render one incident card with editable fields and a rule-level mini chart."""
    st.markdown(
        f"""
        <div class="incident-card">
            <p class="incident-title">{escape(str(incident["title"]))}</p>
            <div class="incident-subtitle">
                {escape(str(incident["dataset_id"]))} · rule {escape(str(incident["rule_id"]))}
            </div>
            <div class="incident-pill-row">
                <span class="incident-pill">{escape(str(incident["severity"]))}</span>
                <span class="incident-pill">{escape(str(incident["status"]))}</span>
                <span class="incident-pill">last seen {escape(str(incident["last_seen_date"]))}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    summary_columns = st.columns(4)
    with summary_columns[0]:
        st.metric("Dataset", str(incident["dataset_id"]))
    with summary_columns[1]:
        st.metric("Assigned Team", str(incident.get("assigned_team") or "unassigned"))
    with summary_columns[2]:
        st.metric("Assigned To", str(incident.get("assigned_to") or "unassigned"))
    with summary_columns[3]:
        resolved_text = str(incident["resolved_at"]) if incident.get("resolved_at") else "active"
        st.metric("Resolved At", resolved_text)
    if st.button(
        "Open dataset page",
        key=f"open-incident-dataset-{incident['incident_id']}",
        width="stretch",
    ):
        open_dataset_page(str(incident["dataset_id"]))

    if incident.get("description"):
        st.write(str(incident["description"]))

    trend_figure = _build_incident_trend_figure(
        dataset_trend=dataset_trend,
        rule_id=str(incident["rule_id"]),
    )
    if trend_figure is not None:
        st.plotly_chart(trend_figure, width="stretch", key=f"trend-{incident['incident_id']}")
    else:
        st.caption("No rule trend history was available for this incident.")

    editor_columns = st.columns([1, 1, 2])
    with editor_columns[0]:
        next_status = st.selectbox(
            "Status",
            options=STATUS_OPTIONS,
            index=STATUS_OPTIONS.index(str(incident["status"])),
            key=f"status-{incident['incident_id']}",
        )
    with editor_columns[1]:
        assigned_to = st.text_input(
            "Assigned To",
            value=str(incident.get("assigned_to") or ""),
            key=f"assigned-to-{incident['incident_id']}",
        )
    with editor_columns[2]:
        notes = st.text_area(
            "Notes",
            value=str(incident.get("notes") or ""),
            key=f"notes-{incident['incident_id']}",
            height=120,
        )

    if st.button("Save incident", key=f"save-{incident['incident_id']}"):
        try:
            update_incident(
                str(incident["incident_id"]),
                status=next_status,
                assigned_to=assigned_to or None,
                notes=notes,
            )
        except APIClientError as exc:
            st.error(str(exc))
        else:
            clear_dashboard_caches()
            st.success("Incident updated.")
            st.rerun()

    st.divider()


def _filter_incidents(
    incidents: list[dict[str, Any]],
    *,
    selected_severities: list[str],
    selected_dataset_ids: list[str],
    selected_owner_teams: list[str],
) -> list[dict[str, Any]]:
    """Apply sidebar filters to incident rows."""
    filtered: list[dict[str, Any]] = []
    for incident in incidents:
        if selected_severities and str(incident["severity"]) not in selected_severities:
            continue
        if selected_dataset_ids and str(incident["dataset_id"]) not in selected_dataset_ids:
            continue
        assigned_team = str(incident.get("assigned_team") or "")
        if selected_owner_teams and assigned_team not in selected_owner_teams:
            continue
        filtered.append(incident)
    return filtered


def _build_workspace_summary(*, status: str, incident_count: int) -> str:
    """Describe the current tab in one short line."""
    status_label = status.capitalize()
    return f"{incident_count} {status_label.lower()} incident(s) matched the current filters."


def _build_incident_trend_figure(
    *,
    dataset_trend: dict[str, Any],
    rule_id: str,
) -> Any | None:
    """Return a mini line chart for the incident's rule if trend points exist."""
    matching_series = next(
        (series for series in dataset_trend.get("series", []) if str(series["rule_id"]) == rule_id),
        None,
    )
    if matching_series is None or not matching_series.get("points"):
        return None

    trend_frame = pd.DataFrame(matching_series["points"])
    if trend_frame.empty:
        return None

    trend_frame["pass_rate_percent"] = trend_frame["pass_rate"] * 100
    figure = px.line(
        trend_frame,
        x="business_date",
        y="pass_rate_percent",
        markers=True,
        title=f"10-day trend · {matching_series['rule_name']}",
    )
    figure.update_layout(
        height=240,
        margin=dict(l=20, r=20, t=45, b=20),
        xaxis_title="Business Date",
        yaxis_title="Pass Rate (%)",
    )
    figure.update_yaxes(range=[0, 100])
    return figure


def _sorted_values(values: Iterable[str]) -> list[str]:
    """Return stable, human-friendly filter values."""
    return sorted(values, key=lambda value: (SEVERITY_ORDER.get(value, 99), value))


main()
