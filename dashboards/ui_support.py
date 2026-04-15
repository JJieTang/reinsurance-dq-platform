from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import streamlit as st

CERTIFICATION_COLORS = {
    "gold": "#896400",
    "silver": "#4f6375",
    "bronze": "#925b2d",
    "uncertified": "#943c3c",
    "deprecated": "#6a3ca0",
}


def compute_30d_slo(runs: list[dict[str, Any]]) -> float | None:
    """Average successful pass rates in the latest 30-day business-date window."""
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


EMPTY_STATE_TONES = {
    "info": {
        "accent": "#355070",
        "background": "rgba(226, 236, 255, 0.85)",
        "border": "rgba(53, 80, 112, 0.18)",
        "eyebrow": "Heads Up",
    },
    "success": {
        "accent": "#0b6e4f",
        "background": "rgba(222, 245, 236, 0.90)",
        "border": "rgba(11, 110, 79, 0.18)",
        "eyebrow": "All Clear",
    },
    "warning": {
        "accent": "#9a6700",
        "background": "rgba(255, 244, 219, 0.92)",
        "border": "rgba(154, 103, 0, 0.18)",
        "eyebrow": "Try This",
    },
}


def render_empty_state(title: str, body: str, *, tone: str = "info") -> None:
    """Render a consistent empty-state card for missing data, filtered views, and calm states."""
    palette = EMPTY_STATE_TONES.get(tone, EMPTY_STATE_TONES["info"])
    st.markdown(
        f"""
        <div style="
            border-radius: 20px;
            padding: 1rem 1.1rem;
            margin: 0.5rem 0 0.75rem 0;
            background: {palette["background"]};
            border: 1px solid {palette["border"]};
            box-shadow: 0 10px 24px rgba(37, 63, 99, 0.05);
        ">
            <div style="
                color: {palette["accent"]};
                font-size: 0.76rem;
                font-weight: 800;
                letter-spacing: 0.06em;
                text-transform: uppercase;
            ">
                {palette["eyebrow"]}
            </div>
            <div style="
                margin-top: 0.35rem;
                color: #17324d;
                font-size: 1.05rem;
                font-weight: 800;
            ">
                {title}
            </div>
            <div style="
                margin-top: 0.45rem;
                color: #41586f;
                line-height: 1.5;
                font-size: 0.95rem;
            ">
                {body}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(
    title: str,
    caption: str,
    *,
    refresh_label: str = "Refresh",
    toolbar_weights: tuple[int, int] = (5, 1),
) -> tuple[Any, bool]:
    """Render a consistent page header and return the left toolbar column plus refresh state."""
    st.title(title)
    st.caption(caption)
    toolbar_left, toolbar_right = st.columns(list(toolbar_weights))
    with toolbar_right:
        st.write("")
        refreshed = st.button(refresh_label, width="stretch")
    return toolbar_left, refreshed


def open_dataset_page(dataset_id: str) -> None:
    """Navigate to the dataset page while preserving the selected dataset id."""
    st.switch_page(
        "pages/2_📋_Dataset.py",
        query_params={"dataset_id": dataset_id},
    )
