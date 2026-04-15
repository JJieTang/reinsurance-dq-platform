from __future__ import annotations

from html import escape
from typing import Any
from urllib.parse import quote

import streamlit as st

from dashboards.api_client import (
    APIClientError,
    clear_dashboard_caches,
    get_glossary_term,
    get_datasets,
    get_glossary,
)
from dashboards.ui_support import render_empty_state


st.set_page_config(page_title="Glossary | Reinsurance DQ Platform", layout="wide")


def main() -> None:
    """Render the business glossary with cross-references into dataset pages."""
    _apply_glossary_styles()
    st.title("Business Glossary")
    st.caption(
        "Look up business terms, see who owns them, and jump from a definition into the "
        "datasets that use that meaning."
    )

    toolbar_left, toolbar_right = st.columns([5, 1])
    with toolbar_left:
        search_query = st.text_input(
            "Search terms",
            placeholder="Try loss ratio, premium, cedent, reported date...",
        ).strip()
    with toolbar_right:
        st.write("")
        if st.button("Refresh", width="stretch"):
            clear_dashboard_caches()
            st.rerun()

    try:
        with st.spinner("Loading glossary terms..."):
            glossary_terms = get_glossary(limit=300)
            datasets = get_datasets(limit=200)
    except APIClientError as exc:
        st.error(str(exc))
        render_empty_state(
            "Glossary metadata is not available yet.",
            "Start the FastAPI service first so the glossary can load business terms and their mappings.",
        )
        st.stop()

    if not glossary_terms:
        render_empty_state(
            "No glossary terms are registered yet.",
            "Seed the metastore before opening this page so business definitions and mappings are available.",
        )
        st.stop()

    selected_domains = st.sidebar.multiselect(
        "Domain",
        options=_build_domain_options(glossary_terms),
    )
    filtered_terms = _filter_terms(
        glossary_terms,
        search_query=search_query,
        selected_domains=selected_domains,
    )

    st.caption(
        _build_summary(
            term_count=len(filtered_terms),
            search_query=search_query,
            selected_domains=selected_domains,
        )
    )

    if not filtered_terms:
        render_empty_state(
            "No glossary terms matched this filter.",
            "Try a broader search phrase or clear one domain filter to widen the glossary results.",
            tone="warning",
        )
        st.stop()

    selected_term_id = _resolve_selected_term_id(filtered_terms)

    list_column, detail_column = st.columns([2, 3])
    with list_column:
        st.markdown("#### Searchable Terms")
        for term in filtered_terms:
            _render_term_card(term, is_selected=str(term["term_id"]) == selected_term_id)

    with detail_column:
        st.markdown("#### Term Detail")
        _render_term_detail(
            term_id=selected_term_id,
            datasets=datasets,
        )


def _apply_glossary_styles() -> None:
    """Inject the visual style for glossary cards and links."""
    st.markdown(
        """
        <style>
        .stApp {
            background:
                radial-gradient(circle at top right, rgba(244, 233, 205, 0.82), transparent 23%),
                linear-gradient(180deg, #fcfcfe 0%, #f4f6fa 100%);
        }
        .glossary-card {
            border-radius: 22px;
            padding: 1rem 1.1rem;
            margin-bottom: 0.9rem;
            background: rgba(255, 255, 255, 0.96);
            border: 1px solid rgba(70, 83, 109, 0.10);
            box-shadow: 0 12px 28px rgba(70, 83, 109, 0.07);
        }
        .glossary-card-selected {
            border: 1px solid rgba(11, 110, 79, 0.35);
            box-shadow: 0 14px 32px rgba(11, 110, 79, 0.10);
        }
        .glossary-title {
            margin: 0;
            color: #17324d;
            font-size: 1.08rem;
            font-weight: 800;
        }
        .glossary-title a {
            color: inherit;
            text-decoration: none;
        }
        .glossary-subtitle {
            margin-top: 0.25rem;
            color: #61768a;
            font-size: 0.9rem;
        }
        .glossary-definition {
            margin-top: 0.75rem;
            color: #314a61;
            line-height: 1.5;
        }
        .glossary-badges {
            margin-top: 0.9rem;
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
        }
        .glossary-badge {
            display: inline-block;
            border-radius: 999px;
            padding: 0.22rem 0.68rem;
            background: #edf3f7;
            color: #37506a;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            font-size: 0.76rem;
            font-weight: 800;
        }
        .usage-chip-row {
            margin-top: 0.9rem;
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
        }
        .usage-chip {
            display: inline-block;
            border-radius: 999px;
            padding: 0.28rem 0.75rem;
            background: #eef7f2;
            color: #0b6e4f;
            font-size: 0.84rem;
            font-weight: 700;
            text-decoration: none;
        }
        .glossary-detail {
            border-radius: 24px;
            padding: 1.2rem 1.25rem;
            background: rgba(255, 255, 255, 0.97);
            border: 1px solid rgba(70, 83, 109, 0.10);
            box-shadow: 0 15px 34px rgba(70, 83, 109, 0.08);
        }
        .detail-title {
            margin: 0;
            color: #17324d;
            font-size: 1.5rem;
            font-weight: 800;
        }
        .detail-subtitle {
            margin-top: 0.25rem;
            color: #61768a;
            font-size: 0.95rem;
        }
        .detail-section-title {
            margin-top: 1rem;
            color: #486075;
            font-size: 0.84rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            font-weight: 800;
        }
        .detail-body {
            margin-top: 0.55rem;
            color: #30495f;
            line-height: 1.55;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _build_domain_options(glossary_terms: list[dict[str, Any]]) -> list[str]:
    """Return sorted distinct glossary domains."""
    return sorted(
        {
            str(term["domain"])
            for term in glossary_terms
            if term.get("domain") not in (None, "")
        }
    )


def _filter_terms(
    glossary_terms: list[dict[str, Any]],
    *,
    search_query: str,
    selected_domains: list[str],
) -> list[dict[str, Any]]:
    """Apply search text and domain facets to glossary terms."""
    normalized_query = search_query.lower()
    filtered_terms: list[dict[str, Any]] = []
    for term in glossary_terms:
        if selected_domains and str(term["domain"]) not in selected_domains:
            continue

        searchable_text = " ".join(
            [
                str(term.get("term_id") or ""),
                str(term.get("term_name") or ""),
                str(term.get("definition") or ""),
                str(term.get("owner") or ""),
                " ".join(
                    f"{usage.get('dataset', '')} {usage.get('column', '')}"
                    for usage in term.get("used_in", [])
                ),
            ]
        ).lower()
        if normalized_query and normalized_query not in searchable_text:
            continue
        filtered_terms.append(term)

    return sorted(
        filtered_terms,
        key=lambda term: (str(term["domain"]), str(term["term_name"]), str(term["term_id"])),
    )


def _build_summary(
    *,
    term_count: int,
    search_query: str,
    selected_domains: list[str],
) -> str:
    """Describe the current glossary filter state."""
    if search_query and selected_domains:
        return (
            f"{term_count} term(s) matched “{search_query}” inside "
            f"{len(selected_domains)} selected domain(s)."
        )
    if search_query:
        return f"{term_count} term(s) matched “{search_query}”."
    if selected_domains:
        return f"{term_count} term(s) matched the selected domains."
    return f"Showing all {term_count} registered business term(s)."


def _resolve_selected_term_id(filtered_terms: list[dict[str, Any]]) -> str:
    """Choose the focused term from the query string or fall back to the first result."""
    requested_term_id = st.query_params.get("term_id")
    valid_term_ids = [str(term["term_id"]) for term in filtered_terms]
    if requested_term_id in valid_term_ids:
        return str(requested_term_id)
    return valid_term_ids[0]


def _render_term_card(term: dict[str, Any], *, is_selected: bool) -> None:
    """Render one compact term card in the searchable list column."""
    term_id = str(term["term_id"])
    term_name = str(term["term_name"])
    first_usage_link = _build_primary_dataset_link(term)
    selected_class = " glossary-card-selected" if is_selected else ""
    term_href = _build_term_focus_link(term_id)
    if first_usage_link is not None:
        term_href = first_usage_link

    st.markdown(
        f"""
        <div class="glossary-card{selected_class}">
            <p class="glossary-title"><a href="{escape(term_href)}">{escape(term_name)}</a></p>
            <div class="glossary-subtitle">
                {escape(term_id)} · {escape(str(term['domain']))}
            </div>
            <div class="glossary-definition">
                {escape(str(term['definition']))}
            </div>
            <div class="glossary-badges">
                <span class="glossary-badge">Owner {escape(str(term['owner']))}</span>
                <span class="glossary-badge">{len(term.get('used_in', []))} usage(s)</span>
            </div>
            <div class="usage-chip-row">
                {_build_usage_chip_markup(term.get("used_in", []))}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.button("Inspect term", key=f"inspect-term-{term_id}", width="stretch"):
        st.query_params["term_id"] = term_id
        st.rerun()


def _render_term_detail(term_id: str, datasets: list[dict[str, Any]]) -> None:
    """Render the focused glossary term with richer cross-reference context."""
    try:
        term = get_glossary_term(term_id)
    except APIClientError as exc:
        st.error(str(exc))
        return

    usage_rows = term.get("used_in", [])
    dataset_lookup = {
        str(dataset["dataset_id"]): dataset for dataset in datasets
    }

    st.markdown(
        f"""
        <div class="glossary-detail">
            <p class="detail-title">{escape(str(term["term_name"]))}</p>
            <div class="detail-subtitle">
                {escape(str(term["term_id"]))} ·
                domain {escape(str(term["domain"]))} ·
                owner {escape(str(term["owner"]))}
            </div>
            <div class="detail-section-title">Definition</div>
            <div class="detail-body">{escape(str(term["definition"]))}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("##### Used In")
    if not usage_rows:
        render_empty_state(
            "This term is not linked to any dataset columns yet.",
            "The definition exists, but no dataset-column mapping has been seeded for it yet.",
        )
        return

    for usage in usage_rows:
        dataset_id = str(usage["dataset"])
        column_name = str(usage["column"])
        dataset = dataset_lookup.get(dataset_id, {})
        dataset_name = str(dataset.get("dataset_name") or dataset_id)
        description = str(dataset.get("description") or "No dataset description was provided yet.")

        st.markdown(
            f"""
            <div class="glossary-card">
                <p class="glossary-title">{escape(dataset_name)}</p>
                <div class="glossary-subtitle">
                    {escape(dataset_id)} · column {escape(column_name)}
                </div>
                <div class="glossary-definition">{escape(description)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown(
            f"[Open dataset page]({_build_dataset_link(dataset_id)})",
        )


def _build_primary_dataset_link(term: dict[str, Any]) -> str | None:
    """Return the first mapped dataset link so term names can deep-link immediately."""
    used_in = term.get("used_in", [])
    if not used_in:
        return None
    return _build_dataset_link(str(used_in[0]["dataset"]))


def _build_term_focus_link(term_id: str) -> str:
    """Return a self-link that focuses the term inside the glossary page."""
    return f"./Glossary?term_id={quote(term_id)}"


def _build_dataset_link(dataset_id: str) -> str:
    """Return the deep-link to the dataset explorer page."""
    return f"./Dataset?dataset_id={quote(dataset_id)}"


def _build_usage_chip_markup(used_in: list[dict[str, Any]]) -> str:
    """Render all usage links for a term as compact chips."""
    chips: list[str] = []
    for usage in used_in:
        dataset_id = str(usage["dataset"])
        column_name = str(usage["column"])
        chips.append(
            f'<a class="usage-chip" href="{escape(_build_dataset_link(dataset_id))}">'
            f"{escape(dataset_id)}.{escape(column_name)}</a>"
        )
    return "".join(chips) if chips else '<span class="glossary-badge">No mappings yet</span>'


main()
