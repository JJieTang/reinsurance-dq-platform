from __future__ import annotations

from html import escape
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from dashboards.api_client import (
    APIClientError,
    clear_dashboard_caches,
    get_dataset_detail,
    get_dataset_runs,
    get_dataset_trend,
    get_datasets,
)
from dashboards.ui_support import CERTIFICATION_COLORS, render_empty_state, render_page_header
from src.contracts.loader import ContractLoadError, load_all_contracts

DEFAULT_SLO_TARGET = 0.95
DEFAULT_TREND_WINDOW_DAYS = 10
TREND_WINDOW_OPTIONS = [10, 20, 30]
STORY_RULE_HINTS = ("loss_ratio", "schema", "volume")


st.set_page_config(page_title="Trends | Reinsurance DQ Platform", layout="wide")


def main() -> None:
    """Render the quality trend page for one dataset across the demo window."""
    _apply_trends_styles()
    toolbar_left, should_refresh = render_page_header(
        "Quality Trends",
        "Watch the quality story across business dates: steady periods, degradations, "
        "sharp incidents, and recovery.",
    )
    if should_refresh:
        clear_dashboard_caches()
        st.rerun()

    try:
        with st.spinner("Loading trend data from the API..."):
            datasets = get_datasets(limit=200)
    except APIClientError as exc:
        st.error(str(exc))
        render_empty_state(
            "Trend data is not available yet.",
            "Start the FastAPI service first so this page can read dataset trend history.",
        )
        st.stop()

    if not datasets:
        render_empty_state(
            "There are no datasets to trend yet.",
            "Seed the metastore before opening trends so the page has datasets and run history.",
        )
        st.stop()

    selected_dataset_id = _resolve_selected_dataset_id(datasets)
    dataset_options = [str(dataset["dataset_id"]) for dataset in datasets]
    with toolbar_left:
        picker_column, window_column = st.columns([2, 1])
    with picker_column:
        selected_dataset_id = st.selectbox(
            "Dataset",
            options=dataset_options,
            index=dataset_options.index(selected_dataset_id),
            format_func=lambda dataset_id: _format_dataset_option(dataset_id, datasets),
        )
    with window_column:
        window_days = st.select_slider(
            "Window (days)",
            options=TREND_WINDOW_OPTIONS,
            value=DEFAULT_TREND_WINDOW_DAYS,
        )
    st.query_params["dataset_id"] = selected_dataset_id

    try:
        with st.spinner("Loading dataset story arc..."):
            dataset_detail = get_dataset_detail(selected_dataset_id)
            recent_runs = get_dataset_runs(selected_dataset_id, limit=30)
            dataset_trend = get_dataset_trend(
                selected_dataset_id,
                days=window_days,
            )
    except APIClientError as exc:
        st.error(str(exc))
        st.stop()

    rule_targets = _load_rule_targets().get(selected_dataset_id, {})
    dataset_slo_target = _compute_dataset_slo_target(rule_targets)

    _render_page_header(dataset_detail, dataset_trend)

    daily_frame = _build_daily_pass_rate_frame(recent_runs)
    if daily_frame.empty and not dataset_trend.get("series"):
        render_empty_state(
            "No trend data is available for this dataset yet.",
            "Run the pipeline for this dataset across business dates so the trend story can appear here.",
        )
        st.stop()

    summary_columns = st.columns(4)
    latest_pass_rate = (
        float(daily_frame.iloc[-1]["pass_rate"]) if not daily_frame.empty else None
    )
    worst_pass_rate = (
        float(daily_frame["pass_rate"].min()) if not daily_frame.empty else None
    )
    days_below_target = (
        int((daily_frame["pass_rate"] < dataset_slo_target).sum())
        if not daily_frame.empty
        else 0
    )

    with summary_columns[0]:
        st.metric("Latest Daily Pass Rate", _format_percent(latest_pass_rate))
    with summary_columns[1]:
        st.metric("Worst Day In Window", _format_percent(worst_pass_rate))
    with summary_columns[2]:
        st.metric(
            f"Days Below {_format_percent(dataset_slo_target)} Target",
            days_below_target,
        )
    with summary_columns[3]:
        st.metric("Rules Tracked", len(dataset_trend.get("series", [])))

    st.markdown("#### Daily Pass Rate")
    if rule_targets:
        st.caption(
            "The red line is derived from the dataset contract by averaging the declared "
            "rule SLO targets. Each mini-chart below uses the exact target for that rule."
        )
    else:
        st.caption(
            "No local contract targets were available for this dataset, so the charts fall "
            "back to the default 95% demo target."
        )
    if daily_frame.empty:
        render_empty_state(
            "No run-level pass-rate history is available yet.",
            "Once runs are recorded, the daily pass-rate chart will appear here.",
        )
    else:
        st.plotly_chart(
            _build_daily_pass_rate_figure(daily_frame, dataset_slo_target),
            width="stretch",
            key=f"daily-pass-rate-{selected_dataset_id}",
        )

    storyline = _build_storyline(
        dataset_trend=dataset_trend,
        rule_targets=rule_targets,
        dataset_slo_target=dataset_slo_target,
    )
    st.markdown("#### Storyline")
    if storyline:
        for sentence in storyline:
            st.write(f"- {sentence}")
    else:
        render_empty_state(
            "Every tracked rule stayed at or above the target.",
            "The selected time window did not show any rule falling below its declared contract target.",
            tone="success",
        )

    st.markdown("#### Rule-Level Trend Stack")
    sorted_series = _sort_rule_series(dataset_trend.get("series", []))
    if not sorted_series:
        render_empty_state(
            "No rule-level trend points are available yet.",
            "Rule mini-charts appear after the API has persisted check history for this dataset.",
        )
        return

    for series in sorted_series:
        _render_rule_trend_card(
            series,
            target_pass_rate=rule_targets.get(str(series["rule_id"]), dataset_slo_target),
            window_days=window_days,
        )


def _apply_trends_styles() -> None:
    """Inject page-level styling so this view feels like a focused analysis workspace."""
    st.markdown(
        """
        <style>
        .stApp {
            background:
                radial-gradient(circle at top left, rgba(210, 225, 255, 0.78), transparent 22%),
                linear-gradient(180deg, #fbfcfe 0%, #eef3f9 100%);
        }
        .trend-hero {
            border-radius: 24px;
            padding: 1.2rem 1.3rem;
            margin-bottom: 1rem;
            background: rgba(255, 255, 255, 0.96);
            border: 1px solid rgba(42, 67, 101, 0.10);
            box-shadow: 0 16px 34px rgba(42, 67, 101, 0.08);
        }
        .trend-hero-title {
            margin: 0;
            color: #17324d;
            font-size: 1.45rem;
            font-weight: 800;
        }
        .trend-hero-subtitle {
            margin-top: 0.28rem;
            color: #61768a;
            font-size: 0.95rem;
        }
        .trend-badge {
            display: inline-block;
            border-radius: 999px;
            padding: 0.28rem 0.8rem;
            font-size: 0.78rem;
            font-weight: 800;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            background: #eff4f8;
        }
        .trend-hero-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.9rem;
            margin-top: 1rem;
        }
        .trend-stat-label {
            font-size: 0.76rem;
            color: #73879b;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            font-weight: 700;
        }
        .trend-stat-value {
            margin-top: 0.22rem;
            color: #17324d;
            font-size: 1rem;
            font-weight: 800;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _resolve_selected_dataset_id(datasets: list[dict[str, Any]]) -> str:
    """Choose the requested dataset, defaulting to claims for the strongest demo narrative."""
    requested_dataset_id = st.query_params.get("dataset_id")
    dataset_ids = [str(dataset["dataset_id"]) for dataset in datasets]
    if requested_dataset_id in dataset_ids:
        return str(requested_dataset_id)
    if "claims" in dataset_ids:
        return "claims"
    return dataset_ids[0]


def _format_dataset_option(dataset_id: str, datasets: list[dict[str, Any]]) -> str:
    """Show both name and identifier in the picker."""
    dataset_lookup = {
        str(dataset["dataset_id"]): dataset for dataset in datasets
    }
    dataset = dataset_lookup[dataset_id]
    return f"{dataset['dataset_name']} ({dataset_id})"


def _render_page_header(
    dataset_detail: dict[str, Any],
    dataset_trend: dict[str, Any],
) -> None:
    """Render the top summary card for the selected dataset."""
    certification = str(dataset_detail["certification"]).lower()
    badge_color = CERTIFICATION_COLORS.get(certification, "#4f6375")
    tracked_rule_count = len(dataset_trend.get("series", []))
    observed_dates = sorted(
        {
            str(point["business_date"])
            for series in dataset_trend.get("series", [])
            for point in series.get("points", [])
        }
    )
    date_window = "No trend dates yet"
    if observed_dates:
        date_window = f"{observed_dates[0]} to {observed_dates[-1]}"

    st.markdown(
        f"""
        <div class="trend-hero">
            <div style="display: flex; justify-content: space-between; gap: 1rem;">
                <div>
                    <p class="trend-hero-title">{escape(str(dataset_detail["dataset_name"]))}</p>
                    <div class="trend-hero-subtitle">
                        {escape(str(dataset_detail["dataset_id"]))} ·
                        {escape(str(dataset_detail["domain"]))} ·
                        owner team {escape(str(dataset_detail["owner_team"]))}
                    </div>
                </div>
                <span class="trend-badge" style="color: {badge_color};">
                    {escape(certification)}
                </span>
            </div>
            <div class="trend-hero-grid">
                <div>
                    <div class="trend-stat-label">Tracked Rules</div>
                    <div class="trend-stat-value">{tracked_rule_count}</div>
                </div>
                <div>
                    <div class="trend-stat-label">Observed Window</div>
                    <div class="trend-stat-value">{escape(date_window)}</div>
                </div>
                <div>
                    <div class="trend-stat-label">Open Incidents</div>
                    <div class="trend-stat-value">{escape(str(dataset_detail["open_incident_count"]))}</div>
                </div>
                <div>
                    <div class="trend-stat-label">Business Owner</div>
                    <div class="trend-stat-value">{escape(str(dataset_detail["business_owner"]))}</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _build_daily_pass_rate_frame(runs: list[dict[str, Any]]) -> pd.DataFrame:
    """Turn recent dataset runs into one chronologically ordered chart frame."""
    rows = [
        {
            "business_date": pd.to_datetime(run["business_date"]),
            "pass_rate": float(run["pass_rate"]),
            "status": str(run["status"]),
            "row_count": run["row_count"],
        }
        for run in runs
        if run.get("pass_rate") is not None
    ]
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows)
    return frame.sort_values("business_date").reset_index(drop=True)


def _build_daily_pass_rate_figure(frame: pd.DataFrame, target_pass_rate: float) -> Any:
    """Build the top-level daily pass-rate line chart with a contract-derived SLO target line."""
    chart_frame = frame.copy()
    chart_frame["pass_rate_percent"] = chart_frame["pass_rate"] * 100

    figure = px.line(
        chart_frame,
        x="business_date",
        y="pass_rate_percent",
        markers=True,
        hover_data={
            "business_date": "|%Y-%m-%d",
            "pass_rate_percent": ":.1f",
            "row_count": True,
            "status": True,
        },
        title="Daily Dataset Pass Rate",
    )
    figure.update_traces(
        name="Daily pass rate",
        line_color="#2563eb",
        marker_color="#2563eb",
    )
    below_target = chart_frame[chart_frame["pass_rate"] < target_pass_rate]
    if not below_target.empty:
        figure.add_scatter(
            x=below_target["business_date"],
            y=below_target["pass_rate_percent"],
            mode="markers",
            name="Below target",
            marker={"color": "#d97706", "size": 10},
        )
    figure.add_hline(
        y=target_pass_rate * 100,
        line_dash="dash",
        line_color="#b91c1c",
        annotation_text=f"{target_pass_rate * 100:.0f}% target",
        annotation_position="top left",
    )
    figure.update_layout(
        height=420,
        margin=dict(l=20, r=20, t=60, b=20),
        xaxis_title="Business Date",
        yaxis_title="Pass Rate (%)",
        legend_title=None,
    )
    figure.update_yaxes(range=[0, 100])
    return figure


@st.cache_data(show_spinner=False)
def _load_rule_targets() -> dict[str, dict[str, float]]:
    """Load rule-level SLO targets from local dataset contracts."""
    try:
        contracts = load_all_contracts()
    except ContractLoadError:
        return {}

    targets_by_dataset: dict[str, dict[str, float]] = {}
    for contract in contracts:
        targets_by_dataset[contract.dataset.id] = {
            rule.id: float(rule.slo.target_pass_rate) for rule in contract.rules
        }
    return targets_by_dataset


def _compute_dataset_slo_target(rule_targets: dict[str, float]) -> float:
    """Derive one dataset-level target from the declared rule targets."""
    if not rule_targets:
        return DEFAULT_SLO_TARGET
    return sum(rule_targets.values()) / len(rule_targets)


def _build_storyline(
    *,
    dataset_trend: dict[str, Any],
    rule_targets: dict[str, float],
    dataset_slo_target: float,
) -> list[str]:
    """Summarize the most interesting rule degradations into plain-language bullets."""
    storyline: list[str] = []
    for series in _sort_rule_series(dataset_trend.get("series", [])):
        points = series.get("points", [])
        if not points:
            continue

        worst_point = min(points, key=lambda point: float(point["pass_rate"]))
        worst_rate = float(worst_point["pass_rate"])
        target_pass_rate = rule_targets.get(str(series["rule_id"]), dataset_slo_target)
        if worst_rate >= target_pass_rate:
            continue

        days_below_target = sum(
            1 for point in points if float(point["pass_rate"]) < target_pass_rate
        )
        storyline.append(
            f"{series['rule_name']} dropped to {_format_percent(worst_rate)} on "
            f"{worst_point['business_date']} and spent {days_below_target} day(s) "
            f"below its {_format_percent(target_pass_rate)} target."
        )

    return storyline[:4]


def _sort_rule_series(series_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort rules so the most visible demo story beats appear first."""
    return sorted(
        series_list,
        key=lambda series: (
            _story_priority(series),
            _worst_pass_rate(series),
            str(series.get("rule_name") or series.get("rule_id")),
        ),
    )


def _story_priority(series: dict[str, Any]) -> int:
    """Give extra priority to the loss-ratio, schema, and volume rules from the plan."""
    identifier = (
        f"{series.get('rule_id', '')} {series.get('rule_name', '')}"
    ).lower()
    for index, hint in enumerate(STORY_RULE_HINTS):
        if hint in identifier:
            return index
    return len(STORY_RULE_HINTS)


def _worst_pass_rate(series: dict[str, Any]) -> float:
    """Return the minimum pass rate for a rule, or 1.0 when no points exist."""
    points = series.get("points", [])
    if not points:
        return 1.0
    return min(float(point["pass_rate"]) for point in points)


def _render_rule_trend_card(
    series: dict[str, Any],
    *,
    target_pass_rate: float,
    window_days: int,
) -> None:
    """Render one rule's selected-window mini chart plus a small summary strip."""
    points = series.get("points", [])
    if not points:
        return

    chart_frame = pd.DataFrame(points)
    chart_frame["business_date"] = pd.to_datetime(chart_frame["business_date"])
    chart_frame["pass_rate_percent"] = chart_frame["pass_rate"] * 100
    chart_frame = chart_frame.sort_values("business_date").reset_index(drop=True)

    worst_rate = float(chart_frame["pass_rate"].min())
    latest_rate = float(chart_frame.iloc[-1]["pass_rate"])
    days_below_target = int((chart_frame["pass_rate"] < target_pass_rate).sum())

    title_columns = st.columns([3, 1, 1, 1])
    with title_columns[0]:
        st.markdown(
            f"##### {escape(str(series['rule_name']))}  "
            f"`{escape(str(series['rule_id']))}`"
        )
    with title_columns[1]:
        st.metric("Worst", _format_percent(worst_rate))
    with title_columns[2]:
        st.metric("Latest", _format_percent(latest_rate))
    with title_columns[3]:
        st.metric(f"Days < {_format_percent(target_pass_rate)}", days_below_target)

    st.plotly_chart(
        _build_rule_trend_figure(
            chart_frame,
            str(series["rule_name"]),
            target_pass_rate=target_pass_rate,
            window_days=window_days,
        ),
        width="stretch",
        key=f"rule-trend-{series['rule_id']}",
    )


def _build_rule_trend_figure(
    chart_frame: pd.DataFrame,
    rule_name: str,
    *,
    target_pass_rate: float,
    window_days: int,
) -> Any:
    """Build one compact rule-level chart so small degradations stay visible."""
    chart_frame = chart_frame.copy()

    figure = px.line(
        chart_frame,
        x="business_date",
        y="pass_rate_percent",
        markers=True,
        hover_data={
            "business_date": "|%Y-%m-%d",
            "pass_rate_percent": ":.1f",
            "checks_evaluated": True,
        },
        title=f"{rule_name} · {window_days}-day rule trend",
    )
    figure.update_traces(
        name="Rule pass rate",
        line_color="#0f766e",
        marker_color="#0f766e",
    )
    below_target = chart_frame[chart_frame["pass_rate"] < target_pass_rate]
    if not below_target.empty:
        figure.add_scatter(
            x=below_target["business_date"],
            y=below_target["pass_rate_percent"],
            mode="markers",
            name="Below target",
            marker={"color": "#dc2626", "size": 9},
        )
    figure.add_hline(
        y=target_pass_rate * 100,
        line_dash="dot",
        line_color="#b91c1c",
    )
    figure.update_layout(
        height=240,
        margin=dict(l=20, r=20, t=50, b=20),
        xaxis_title="Business Date",
        yaxis_title="Pass Rate (%)",
        legend_title=None,
    )
    figure.update_yaxes(range=[0, 100])
    return figure


def _format_percent(value: float | None) -> str:
    """Render decimal pass rates as percent text."""
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


main()
