from __future__ import annotations

import json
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
    get_dataset_quarantine,
    get_dataset_runs,
    get_datasets,
    get_lineage_graph,
    update_incident,
)
from dashboards.ui_support import (
    CERTIFICATION_COLORS,
    compute_30d_slo,
    render_empty_state,
    render_page_header,
)

TAB_LABELS = [
    "Overview",
    "Schema",
    "Quality",
    "Incidents",
    "Quarantine",
    "Lineage",
]

st.set_page_config(page_title="Dataset | Reinsurance DQ Platform", layout="wide")


def main() -> None:
    """Render one dataset detail page with a Day 7 overview-focused layout."""
    _apply_dataset_styles()
    toolbar_left, should_refresh = render_page_header(
        "Dataset Explorer",
        "Inspect one dataset's ownership, quality posture, and recent operating context.",
    )
    if should_refresh:
        clear_dashboard_caches()
        st.rerun()

    try:
        with st.spinner("Loading dataset metadata..."):
            datasets = get_datasets(limit=200)
    except APIClientError as exc:
        st.error(str(exc))
        render_empty_state(
            "Dataset metadata is not available yet.",
            "Start the FastAPI service first so this page can load dataset metadata and recent runs.",
        )
        st.stop()

    if not datasets:
        render_empty_state(
            "No datasets are registered yet.",
            "Seed the metastore before opening this page so the explorer has dataset choices.",
        )
        st.stop()

    selected_dataset_id = _resolve_selected_dataset_id(datasets)
    dataset_options = [dataset["dataset_id"] for dataset in datasets]
    with toolbar_left:
        selected_dataset_id = st.selectbox(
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
        _render_schema_tab(dataset_detail)

    with quality_tab:
        _render_quality_tab(selected_dataset_id, recent_runs)

    with incidents_tab:
        _render_incidents_tab(open_incidents)

    with quarantine_tab:
        _render_quarantine_tab(selected_dataset_id)

    with lineage_tab:
        _render_lineage_tab(selected_dataset_id)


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
    slo_30d = compute_30d_slo(recent_runs)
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
        render_empty_state(
            "No runs have been recorded yet.",
            "Run the pipeline for this dataset first so the overview can show activity history.",
        )
    else:
        st.dataframe(_build_runs_dataframe(recent_runs), width="stretch", hide_index=True)

    st.markdown("#### Column Preview")
    if not dataset_detail["columns"]:
        render_empty_state(
            "No column profiles are available yet.",
            "Column profiling appears after the pipeline has profiled schema and sample values.",
        )
    else:
        st.dataframe(
            _build_columns_dataframe(dataset_detail["columns"]),
            width="stretch",
            hide_index=True,
        )


def _render_schema_tab(dataset_detail: dict[str, Any]) -> None:
    """Render the full schema and profile table."""
    st.markdown("#### Schema Contract vs Profile")
    if not dataset_detail["columns"]:
        render_empty_state(
            "The schema table is still empty.",
            "Run the pipeline first so contract columns can be compared against profiled columns.",
        )
        return

    st.dataframe(
        _build_schema_dataframe(dataset_detail["columns"]),
        width="stretch",
        hide_index=True,
    )


def _render_quality_tab(dataset_id: str, recent_runs: list[dict[str, Any]]) -> None:
    """Render run history plus drill-down for one selected run."""
    st.markdown("#### Recent Runs")
    if not recent_runs:
        render_empty_state(
            "No runs are available to inspect.",
            "Once this dataset has at least one pipeline run, you will be able to drill into checks here.",
        )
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
        render_empty_state(
            "This run has no persisted checks.",
            "Failed or partial runs can land here before individual rule results are written.",
        )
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
        render_empty_state(
            "No open incidents for this dataset.",
            "That means no active rule failures are waiting for attention right now.",
            tone="success",
        )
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


def _render_quarantine_tab(dataset_id: str) -> None:
    """Render recent quarantined row samples for the selected dataset."""
    st.markdown("#### Quarantined Row Samples")
    try:
        quarantine_rows = get_dataset_quarantine(dataset_id, limit=50)
    except APIClientError as exc:
        st.error(str(exc))
        return

    if not quarantine_rows:
        render_empty_state(
            "No quarantined rows were recorded.",
            "This dataset has not captured any sample failing rows in the current history window.",
            tone="success",
        )
        return

    quarantine_frame = _build_quarantine_dataframe(quarantine_rows)
    st.caption(
        f"Showing {len(quarantine_frame)} sampled failing row(s). The payload is flattened so "
        "business columns stay readable instead of appearing as nested JSON."
    )
    st.dataframe(
        quarantine_frame,
        width="stretch",
        hide_index=True,
    )


def _render_lineage_tab(dataset_id: str) -> None:
    """Render one-hop upstream and downstream lineage for the selected dataset."""
    st.markdown("#### Immediate Lineage")
    try:
        lineage_graph = get_lineage_graph()
    except APIClientError as exc:
        st.error(str(exc))
        return

    upstream_rows, downstream_rows = _build_lineage_tables(dataset_id, lineage_graph)
    upstream_column, downstream_column = st.columns(2)
    with upstream_column:
        st.markdown("##### Upstream")
        if upstream_rows.empty:
            render_empty_state(
                "No immediate upstream lineage was recorded.",
                "This dataset does not currently have a one-hop upstream dependency in the seeded graph.",
            )
        else:
            st.dataframe(upstream_rows, width="stretch", hide_index=True)
    with downstream_column:
        st.markdown("##### Downstream")
        if downstream_rows.empty:
            render_empty_state(
                "No immediate downstream lineage was recorded.",
                "This dataset does not currently have a one-hop downstream dependency in the seeded graph.",
            )
        else:
            st.dataframe(downstream_rows, width="stretch", hide_index=True)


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


def _build_schema_dataframe(columns: list[dict[str, Any]]) -> pd.DataFrame:
    """Transform full column metadata into the schema tab table."""
    return pd.DataFrame(
        [
            {
                "Column": column["column_name"],
                "Ordinal": (
                    column.get("ordinal_position")
                    if column.get("ordinal_position") is not None
                    else "n/a"
                ),
                "Type": column["data_type"],
                "Required": "Yes" if column["is_required"] else "No",
                "Glossary": column.get("glossary_term_id") or "n/a",
                "Null Rate": _format_ratio(column.get("null_rate")),
                "Distinct": (
                    column.get("distinct_count")
                    if column.get("distinct_count") is not None
                    else "n/a"
                ),
                "PII Flag": "Yes" if column.get("pii_flag") else "No",
                "Sample Values": ", ".join(column.get("sample_values") or []) or "n/a",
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


def _build_quarantine_dataframe(quarantine_rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Flatten quarantine payloads into a reviewable table."""
    flattened_rows: list[dict[str, Any]] = []
    for row in quarantine_rows:
        payload = {
            str(key): _stringify_quarantine_value(value)
            for key, value in row.get("row_payload", {}).items()
        }
        flattened_rows.append(
            {
                "Business Date": row["business_date"],
                "Rule": row["rule_id"],
                "Run ID": row["run_id"],
                **payload,
            }
        )
    frame = pd.DataFrame(flattened_rows)
    if frame.empty:
        return frame

    leading_columns = ["Business Date", "Rule", "Run ID"]
    payload_columns = sorted(
        column_name for column_name in frame.columns if column_name not in leading_columns
    )
    return frame[leading_columns + payload_columns]


def _stringify_quarantine_value(value: Any) -> Any:
    """Keep scalar values readable and serialize nested payload fragments compactly."""
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    return value


def _build_lineage_tables(
    dataset_id: str,
    lineage_graph: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build one-hop upstream and downstream lineage tables for one dataset."""
    nodes_by_id = {node["node_id"]: node for node in lineage_graph.get("nodes", [])}
    upstream_rows: list[dict[str, Any]] = []
    downstream_rows: list[dict[str, Any]] = []

    for edge in lineage_graph.get("edges", []):
        from_node = nodes_by_id.get(edge["from_node_id"], {})
        to_node = nodes_by_id.get(edge["to_node_id"], {})
        if str(to_node.get("dataset_id")) == dataset_id:
            upstream_rows.append(
                {
                    "Source": from_node.get("label") or from_node.get("node_id") or "unknown",
                    "Layer": from_node.get("layer") or "unknown",
                    "Transformation": edge.get("transformation") or "n/a",
                }
            )
        if str(from_node.get("dataset_id")) == dataset_id:
            downstream_rows.append(
                {
                    "Target": to_node.get("label") or to_node.get("node_id") or "unknown",
                    "Layer": to_node.get("layer") or "unknown",
                    "Transformation": edge.get("transformation") or "n/a",
                }
            )

    return pd.DataFrame(upstream_rows), pd.DataFrame(downstream_rows)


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
