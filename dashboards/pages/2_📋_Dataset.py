from __future__ import annotations

from datetime import date, timedelta
from html import escape
from typing import Any

import pandas as pd
import streamlit as st

from dashboards.api_client import (
    APIClientError,
    clear_dashboard_caches,
    get_dataset_checks,
    get_dataset_detail,
    get_incidents,
    get_dataset_runs,
    get_datasets,
    update_incident,
)

TAB_LABELS = [
    "Overview",
    "Schema",
    "Quality",
    "Incidents",
    "Quarantine",
    "Lineage",
]

CERTIFICATION_COLORS = {
    "gold": "#896400",
    "silver": "#4f6375",
    "bronze": "#925b2d",
    "uncertified": "#943c3c",
    "deprecated": "#6a3ca0",
}


st.set_page_config(page_title="Dataset | Reinsurance DQ Platform", layout="wide")


def main() -> None:
    """Render one dataset detail page with a Day 7 overview-focused layout."""
    _apply_dataset_styles()
    st.title("Dataset Explorer")
    st.caption("Inspect one dataset's ownership, quality posture, and recent operating context.")

    toolbar_left, toolbar_right = st.columns([4, 1])
    with toolbar_right:
        st.write("")
        if st.button("Refresh", width="stretch"):
            clear_dashboard_caches()
            st.rerun()

    try:
        with st.spinner("Loading dataset metadata..."):
            datasets = get_datasets(limit=200)
    except APIClientError as exc:
        st.error(str(exc))
        st.info("Start the FastAPI service first so the dataset page can load metadata.")
        st.stop()

    if not datasets:
        st.info("No datasets are registered yet. Seed the metastore before opening this page.")
        st.stop()

    selected_dataset_id = _resolve_selected_dataset_id(datasets)
    dataset_options = [dataset["dataset_id"] for dataset in datasets]
    selected_dataset_id = toolbar_left.selectbox(
        "Dataset",
        options=dataset_options,
        index=dataset_options.index(selected_dataset_id),
        format_func=lambda dataset_id: _format_dataset_option(dataset_id, datasets),
    )
    st.query_params["dataset_id"] = selected_dataset_id

    try:
        with st.spinner("Loading dataset detail and recent runs..."):
            dataset_detail = get_dataset_detail(selected_dataset_id)
            recent_runs = get_dataset_runs(selected_dataset_id, limit=10)
            open_incidents = get_incidents(
                status="open",
                dataset_id=selected_dataset_id,
                limit=100,
            )
    except APIClientError as exc:
        st.error(str(exc))
        st.stop()

    _render_dataset_header(dataset_detail, recent_runs)

    overview_tab, schema_tab, quality_tab, incidents_tab, quarantine_tab, lineage_tab = st.tabs(
        TAB_LABELS
    )

    with overview_tab:
        _render_overview_tab(dataset_detail, recent_runs)

    with schema_tab:
        st.info("Schema tab lands in the next commit. The column metadata is already available here.")

    with quality_tab:
        _render_quality_tab(selected_dataset_id, recent_runs)

    with incidents_tab:
        _render_incidents_tab(open_incidents)

    with quarantine_tab:
        st.info("Quarantine tab lands after we expose failing-row samples from the backend.")

    with lineage_tab:
        st.info("Lineage tab lands after we add the mini graph view.")


def _apply_dataset_styles() -> None:
    """Inject the custom styling for the dataset detail page."""
    st.markdown(
        """
        <style>
        .stApp {
            background:
                radial-gradient(circle at top left, rgba(243, 223, 194, 0.62), transparent 24%),
                linear-gradient(180deg, #fbfbfd 0%, #f2f5f9 100%);
        }
        .dataset-hero {
            border-radius: 24px;
            padding: 1.25rem 1.35rem;
            background: rgba(255, 255, 255, 0.96);
            border: 1px solid rgba(44, 68, 91, 0.10);
            box-shadow: 0 16px 34px rgba(44, 68, 91, 0.08);
            margin-bottom: 1rem;
        }
        .dataset-hero-top {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 1rem;
        }
        .dataset-hero-title {
            margin: 0;
            color: #17324d;
            font-size: 1.5rem;
            font-weight: 800;
        }
        .dataset-hero-subtitle {
            margin-top: 0.25rem;
            color: #5d7184;
            font-size: 0.95rem;
        }
        .dataset-badge {
            display: inline-block;
            border-radius: 999px;
            padding: 0.28rem 0.8rem;
            font-size: 0.78rem;
            font-weight: 800;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            background: #eff4f8;
        }
        .dataset-hero-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.9rem;
            margin-top: 1rem;
        }
        .dataset-stat-label {
            font-size: 0.78rem;
            color: #718397;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            font-weight: 700;
        }
        .dataset-stat-value {
            margin-top: 0.22rem;
            color: #17324d;
            font-size: 1.05rem;
            font-weight: 800;
        }
        .overview-card {
            border-radius: 20px;
            padding: 1rem 1.1rem;
            background: rgba(255, 255, 255, 0.95);
            border: 1px solid rgba(44, 68, 91, 0.09);
            box-shadow: 0 12px 28px rgba(44, 68, 91, 0.06);
            height: 100%;
        }
        .overview-card-title {
            font-size: 0.92rem;
            color: #5f7385;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            font-weight: 800;
        }
        .overview-card-body {
            margin-top: 0.75rem;
            color: #26415b;
            line-height: 1.55;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _resolve_selected_dataset_id(datasets: list[dict[str, Any]]) -> str:
    """Choose the dataset id from the query string, falling back to the first result."""
    requested_dataset_id = st.query_params.get("dataset_id")
    dataset_ids = {str(dataset["dataset_id"]) for dataset in datasets}
    if requested_dataset_id in dataset_ids:
        return str(requested_dataset_id)
    return str(datasets[0]["dataset_id"])


def _format_dataset_option(dataset_id: str, datasets: list[dict[str, Any]]) -> str:
    """Show both dataset id and display name in the picker."""
    dataset_lookup = {str(dataset["dataset_id"]): dataset for dataset in datasets}
    dataset = dataset_lookup[dataset_id]
    return f"{dataset['dataset_name']} ({dataset_id})"


def _render_dataset_header(dataset_detail: dict[str, Any], recent_runs: list[dict[str, Any]]) -> None:
    """Render the top summary card for one dataset."""
    certification = str(dataset_detail["certification"]).lower()
    badge_color = CERTIFICATION_COLORS.get(certification, "#4f6375")
    slo_30d = _compute_30d_slo(recent_runs)
    latest_run = recent_runs[0] if recent_runs else None
    latest_run_text = "No runs recorded yet"
    if latest_run is not None:
        latest_run_text = (
            f"{latest_run['business_date']} · {latest_run['status']} · "
            f"{_format_percent(latest_run.get('pass_rate'))}"
        )

    st.markdown(
        f"""
        <div class="dataset-hero">
            <div class="dataset-hero-top">
                <div>
                    <p class="dataset-hero-title">{escape(str(dataset_detail["dataset_name"]))}</p>
                    <div class="dataset-hero-subtitle">
                        {escape(str(dataset_detail["dataset_id"]))} ·
                        {escape(str(dataset_detail["domain"]))} ·
                        owner team {escape(str(dataset_detail["owner_team"]))}
                    </div>
                </div>
                <span class="dataset-badge" style="color: {badge_color};">
                    {escape(certification)}
                </span>
            </div>
            <div class="dataset-hero-grid">
                <div>
                    <div class="dataset-stat-label">Business Owner</div>
                    <div class="dataset-stat-value">{escape(str(dataset_detail["business_owner"]))}</div>
                </div>
                <div>
                    <div class="dataset-stat-label">Data Steward</div>
                    <div class="dataset-stat-value">{escape(str(dataset_detail["data_steward"]))}</div>
                </div>
                <div>
                    <div class="dataset-stat-label">30d SLO</div>
                    <div class="dataset-stat-value">{escape(_format_percent(slo_30d))}</div>
                </div>
                <div>
                    <div class="dataset-stat-label">Open Incidents</div>
                    <div class="dataset-stat-value">{escape(str(dataset_detail["open_incident_count"]))}</div>
                </div>
            </div>
            <div class="dataset-hero-grid">
                <div>
                    <div class="dataset-stat-label">Sensitivity</div>
                    <div class="dataset-stat-value">{escape(str(dataset_detail["sensitivity"]))}</div>
                </div>
                <div>
                    <div class="dataset-stat-label">Tier</div>
                    <div class="dataset-stat-value">{escape(str(dataset_detail["tier"]))}</div>
                </div>
                <div>
                    <div class="dataset-stat-label">Glossary Coverage</div>
                    <div class="dataset-stat-value">{escape(_format_ratio(dataset_detail["glossary_coverage"]))}</div>
                </div>
                <div>
                    <div class="dataset-stat-label">Latest Run</div>
                    <div class="dataset-stat-value">{escape(latest_run_text)}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_overview_tab(dataset_detail: dict[str, Any], recent_runs: list[dict[str, Any]]) -> None:
    """Render the Day 7 overview content."""
    latest_run = recent_runs[0] if recent_runs else None
    column_count = len(dataset_detail["columns"])
    required_column_count = sum(1 for column in dataset_detail["columns"] if column["is_required"])

    top_left, top_right = st.columns([3, 2])
    with top_left:
        st.markdown(
            f"""
            <div class="overview-card">
                <div class="overview-card-title">About This Dataset</div>
                <div class="overview-card-body">
                    {escape(str(dataset_detail.get("description") or "No description provided yet."))}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with top_right:
        st.markdown(
            f"""
            <div class="overview-card">
                <div class="overview-card-title">Catalog Snapshot</div>
                <div class="overview-card-body">
                    <strong>Source path:</strong> {escape(str(dataset_detail.get("source_path") or "Unknown"))}<br>
                    <strong>Schema hash:</strong> {escape(str(dataset_detail.get("current_schema_hash") or "Not profiled yet"))}<br>
                    <strong>Columns:</strong> {column_count}<br>
                    <strong>Required columns:</strong> {required_column_count}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    metric_columns = st.columns(4)
    with metric_columns[0]:
        st.metric("Columns Profiled", column_count)
    with metric_columns[1]:
        st.metric("Required Columns", required_column_count)
    with metric_columns[2]:
        st.metric("Latest Pass Rate", _format_percent(latest_run.get("pass_rate") if latest_run else None))
    with metric_columns[3]:
        latest_row_count = "n/a" if latest_run is None or latest_run["row_count"] is None else latest_run["row_count"]
        st.metric("Latest Row Count", latest_row_count)

    st.markdown("#### Recent Activity")
    if not recent_runs:
        st.info("No pipeline runs have been recorded for this dataset yet.")
    else:
        st.dataframe(_build_runs_dataframe(recent_runs), width="stretch", hide_index=True)

    st.markdown("#### Column Preview")
    if not dataset_detail["columns"]:
        st.info("No column profiles are available yet.")
    else:
        st.dataframe(
            _build_columns_dataframe(dataset_detail["columns"]),
            width="stretch",
            hide_index=True,
        )


def _render_quality_tab(dataset_id: str, recent_runs: list[dict[str, Any]]) -> None:
    """Render run history plus drill-down for one selected run."""
    st.markdown("#### Recent Runs")
    if not recent_runs:
        st.info("No pipeline runs are available yet, so there are no checks to inspect.")
        return

    st.dataframe(_build_runs_dataframe(recent_runs), width="stretch", hide_index=True)

    run_options = [run["run_id"] for run in recent_runs]
    selected_run_id = st.selectbox(
        "Inspect run",
        options=run_options,
        format_func=lambda run_id: _format_run_option(run_id, recent_runs),
        key=f"quality-run-selector-{dataset_id}",
    )
    selected_run = next(run for run in recent_runs if run["run_id"] == selected_run_id)

    try:
        check_results = get_dataset_checks(dataset_id, selected_run_id)
    except APIClientError as exc:
        st.error(str(exc))
        return

    selected_run_columns = st.columns(4)
    with selected_run_columns[0]:
        st.metric("Business Date", str(selected_run["business_date"]))
    with selected_run_columns[1]:
        st.metric("Run Status", str(selected_run["status"]).capitalize())
    with selected_run_columns[2]:
        st.metric("Pass Rate", _format_percent(selected_run.get("pass_rate")))
    with selected_run_columns[3]:
        st.metric("Checks Recorded", len(check_results))

    st.markdown("#### Run Check Results")
    if not check_results:
        st.info("This run has no persisted checks. Failed pipeline runs can end up here.")
        return

    st.dataframe(
        _build_checks_dataframe(check_results),
        width="stretch",
        hide_index=True,
    )


def _render_incidents_tab(open_incidents: list[dict[str, Any]]) -> None:
    """Render editable incident cards for the selected dataset."""
    st.markdown("#### Open Incidents")
    if not open_incidents:
        st.success("No open incidents for this dataset right now.")
        return

    for incident in open_incidents:
        title = (
            f"{incident['title']} · severity={incident['severity']} · "
            f"last seen {incident['last_seen_date']}"
        )
        with st.expander(title, expanded=False):
            summary_columns = st.columns(3)
            with summary_columns[0]:
                st.metric("Status", str(incident["status"]).capitalize())
            with summary_columns[1]:
                st.metric("Assigned Team", str(incident.get("assigned_team") or "unassigned"))
            with summary_columns[2]:
                st.metric("Rule", str(incident["rule_id"]))

            if incident.get("description"):
                st.write(str(incident["description"]))

            current_notes = str(incident.get("notes") or "")
            notes_key = f"incident-notes-{incident['incident_id']}"
            notes_value = st.text_area(
                "Investigation notes",
                value=current_notes,
                key=notes_key,
                height=120,
            )

            if st.button(
                "Save notes",
                key=f"save-incident-{incident['incident_id']}",
            ):
                try:
                    update_incident(
                        str(incident["incident_id"]),
                        notes=notes_value,
                    )
                except APIClientError as exc:
                    st.error(str(exc))
                else:
                    clear_dashboard_caches()
                    st.success("Incident notes saved.")
                    st.rerun()


def _build_runs_dataframe(runs: list[dict[str, Any]]) -> pd.DataFrame:
    """Transform recent run payloads into a compact table."""
    return pd.DataFrame(
        [
            {
                "Business Date": run["business_date"],
                "Status": run["status"],
                "Pass Rate": _format_percent(run.get("pass_rate")),
                "Rows": run["row_count"] if run["row_count"] is not None else "n/a",
                "Run ID": run["run_id"],
            }
            for run in runs
        ]
    )


def _build_columns_dataframe(columns: list[dict[str, Any]]) -> pd.DataFrame:
    """Transform column metadata into a preview table."""
    return pd.DataFrame(
        [
            {
                "Column": column["column_name"],
                "Type": column["data_type"],
                "Required": "Yes" if column["is_required"] else "No",
                "Glossary": column.get("glossary_term_id") or "n/a",
                "Null Rate": _format_ratio(column.get("null_rate")),
                "Distinct": column.get("distinct_count") if column.get("distinct_count") is not None else "n/a",
            }
            for column in columns
        ]
    )


def _build_checks_dataframe(check_results: list[dict[str, Any]]) -> pd.DataFrame:
    """Transform check payloads into a drill-down table."""
    return pd.DataFrame(
        [
            {
                "Rule": check["rule_name"] or check["rule_id"],
                "Type": check["rule_type"],
                "Severity": check["severity"],
                "Column": check.get("column_ref") or "dataset",
                "Passed": "Yes" if check["passed"] else "No",
                "Failure Rate": _format_ratio(check.get("failure_rate")),
                "Failed Rows": check["records_failed"],
                "Details": check.get("details") or "",
            }
            for check in check_results
        ]
    )


def _compute_30d_slo(runs: list[dict[str, Any]]) -> float | None:
    """Average successful pass rates in the latest 30-day window."""
    eligible_runs = [
        run for run in runs if run["status"] == "succeeded" and run["pass_rate"] is not None
    ]
    if not eligible_runs:
        return None

    latest_business_date = max(
        date.fromisoformat(str(run["business_date"])) for run in eligible_runs
    )
    cutoff_date = latest_business_date - timedelta(days=29)
    pass_rates = [
        float(run["pass_rate"])
        for run in eligible_runs
        if date.fromisoformat(str(run["business_date"])) >= cutoff_date
    ]
    if not pass_rates:
        return None
    return sum(pass_rates) / len(pass_rates)


def _format_run_option(run_id: str, runs: list[dict[str, Any]]) -> str:
    """Render the run selector label for a given run id."""
    run_lookup = {str(run["run_id"]): run for run in runs}
    run = run_lookup[run_id]
    return (
        f"{run['business_date']} · {run['status']} · "
        f"{_format_percent(run.get('pass_rate'))}"
    )


def _format_percent(value: float | None) -> str:
    """Format optional ratios as percentages."""
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def _format_ratio(value: float | None) -> str:
    """Format optional ratios with one decimal percent."""
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


main()
