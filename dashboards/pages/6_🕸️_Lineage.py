from __future__ import annotations

from html import escape
from typing import Any
from urllib.parse import quote

import streamlit as st

from dashboards.api_client import (
    APIClientError,
    clear_dashboard_caches,
    get_datasets,
    get_lineage_graph,
)
from dashboards.ui_support import (
    CERTIFICATION_COLORS,
    open_dataset_page,
    render_empty_state,
    render_page_header,
)

LAYER_ORDER = ("source", "raw", "curated", "reporting")
LAYER_X_POSITIONS = {
    "source": 0,
    "raw": 220,
    "curated": 440,
    "reporting": 660,
}
LAYER_LABELS = {
    "source": "Source",
    "raw": "Raw",
    "curated": "Curated",
    "reporting": "Reporting",
}
SOURCE_NODE_COLOR = "#6b7280"
UNKNOWN_CERTIFICATION_COLOR = "#4f6375"


st.set_page_config(page_title="Lineage | Reinsurance DQ Platform", layout="wide")


def main() -> None:
    """Render the medallion-style lineage graph and supporting summaries."""
    _apply_lineage_styles()
    toolbar_left, should_refresh = render_page_header(
        "Lineage Graph",
        "Trace data from source through raw, curated, and reporting layers, then jump into "
        "the datasets that sit behind each node.",
    )
    if should_refresh:
        clear_dashboard_caches()
        st.rerun()

    try:
        with st.spinner("Loading lineage graph..."):
            datasets = get_datasets(limit=200)
            lineage_graph = get_lineage_graph()
    except APIClientError as exc:
        st.error(str(exc))
        render_empty_state(
            "Lineage data is not available yet.",
            "Start the FastAPI service first so the lineage page can load nodes and edges.",
        )
        st.stop()

    if not lineage_graph.get("nodes"):
        render_empty_state(
            "No lineage graph has been seeded yet.",
            "Run the metastore seed flow first so source, raw, curated, and reporting nodes appear.",
        )
        st.stop()

    dataset_lookup = {
        str(dataset["dataset_id"]): dataset for dataset in datasets
    }
    selected_dataset_id = _resolve_dataset_focus(dataset_lookup)
    dataset_options = sorted(dataset_lookup.keys())
    with toolbar_left:
        selected_dataset_id = st.selectbox(
            "Dataset",
            options=dataset_options,
            index=dataset_options.index(selected_dataset_id),
            format_func=lambda dataset_id: _format_dataset_option(dataset_id, dataset_lookup),
        )
    st.query_params["dataset_id"] = selected_dataset_id

    _render_layer_summary(lineage_graph, dataset_lookup)
    _render_certification_legend()

    try:
        graph_html = _build_lineage_html(
            lineage_graph=lineage_graph,
            dataset_lookup=dataset_lookup,
            focused_dataset_id=selected_dataset_id,
        )
    except RuntimeError as exc:
        st.error(str(exc))
        render_empty_state(
            "The interactive graph could not be rendered.",
            "Install project dependencies, including `pyvis`, before opening the lineage page.",
        )
        st.stop()
    st.iframe(graph_html, height=760, width="stretch")

    st.markdown("#### Dataset-Focused Context")
    _render_focus_context(
        lineage_graph=lineage_graph,
        dataset_lookup=dataset_lookup,
        focused_dataset_id=selected_dataset_id,
    )


def _apply_lineage_styles() -> None:
    """Inject the custom styling used by the lineage page."""
    st.markdown(
        """
        <style>
        .stApp {
            background:
                radial-gradient(circle at top left, rgba(220, 231, 247, 0.86), transparent 24%),
                linear-gradient(180deg, #fbfcfe 0%, #eff3f8 100%);
        }
        .lineage-summary-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 0.9rem;
            margin-bottom: 1rem;
        }
        .lineage-summary-card {
            border-radius: 22px;
            padding: 1rem 1.1rem;
            background: rgba(255, 255, 255, 0.96);
            border: 1px solid rgba(63, 81, 115, 0.10);
            box-shadow: 0 12px 28px rgba(63, 81, 115, 0.07);
        }
        .lineage-summary-label {
            font-size: 0.78rem;
            color: #6f8295;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            font-weight: 800;
        }
        .lineage-summary-value {
            margin-top: 0.3rem;
            color: #17324d;
            font-size: 1.35rem;
            font-weight: 800;
        }
        .lineage-summary-caption {
            margin-top: 0.5rem;
            color: #55697d;
            line-height: 1.45;
            font-size: 0.92rem;
        }
        .legend-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.55rem;
            margin-bottom: 1rem;
        }
        .legend-chip {
            display: inline-block;
            border-radius: 999px;
            padding: 0.28rem 0.8rem;
            background: rgba(255, 255, 255, 0.94);
            border: 1px solid rgba(63, 81, 115, 0.10);
            color: #17324d;
            font-size: 0.83rem;
            font-weight: 700;
        }
        .focus-card {
            border-radius: 22px;
            padding: 1rem 1.1rem;
            margin-bottom: 0.9rem;
            background: rgba(255, 255, 255, 0.96);
            border: 1px solid rgba(63, 81, 115, 0.10);
            box-shadow: 0 12px 28px rgba(63, 81, 115, 0.07);
        }
        .focus-title {
            margin: 0;
            color: #17324d;
            font-size: 1.08rem;
            font-weight: 800;
        }
        .focus-subtitle {
            margin-top: 0.2rem;
            color: #61768a;
            font-size: 0.92rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _resolve_dataset_focus(dataset_lookup: dict[str, dict[str, Any]]) -> str:
    """Pick the focused dataset from the query string, falling back to claims."""
    requested_dataset_id = st.query_params.get("dataset_id")
    dataset_ids = list(dataset_lookup.keys())
    if requested_dataset_id in dataset_ids:
        return str(requested_dataset_id)
    if "claims" in dataset_ids:
        return "claims"
    return dataset_ids[0]


def _format_dataset_option(
    dataset_id: str,
    dataset_lookup: dict[str, dict[str, Any]],
) -> str:
    """Show both dataset name and identifier in the focus selector."""
    dataset = dataset_lookup[dataset_id]
    return f"{dataset['dataset_name']} ({dataset_id})"


def _render_layer_summary(
    lineage_graph: dict[str, Any],
    dataset_lookup: dict[str, dict[str, Any]],
) -> None:
    """Render one card per lineage layer so the four-step structure is obvious."""
    nodes = lineage_graph.get("nodes", [])
    cards: list[str] = []
    for layer in LAYER_ORDER:
        layer_nodes = [node for node in nodes if str(node.get("layer")) == layer]
        dataset_backed_nodes = sum(
            1 for node in layer_nodes if str(node.get("dataset_id") or "") in dataset_lookup
        )
        cards.append(
            f"""
            <div class="lineage-summary-card">
                <div class="lineage-summary-label">{escape(LAYER_LABELS[layer])}</div>
                <div class="lineage-summary-value">{len(layer_nodes)}</div>
                <div class="lineage-summary-caption">
                    {dataset_backed_nodes} node(s) link to a dataset explorer page.
                </div>
            </div>
            """
        )

    st.markdown(
        f'<div class="lineage-summary-grid">{"".join(cards)}</div>',
        unsafe_allow_html=True,
    )


def _render_certification_legend() -> None:
    """Explain the node coloring used in the graph."""
    legend_items = [
        _build_legend_chip("Source / external", SOURCE_NODE_COLOR),
        _build_legend_chip("Gold", CERTIFICATION_COLORS["gold"]),
        _build_legend_chip("Silver", CERTIFICATION_COLORS["silver"]),
        _build_legend_chip("Bronze", CERTIFICATION_COLORS["bronze"]),
        _build_legend_chip("Uncertified", CERTIFICATION_COLORS["uncertified"]),
        _build_legend_chip("Deprecated", CERTIFICATION_COLORS["deprecated"]),
    ]
    st.markdown(
        f'<div class="legend-row">{"".join(legend_items)}</div>',
        unsafe_allow_html=True,
    )


def _build_legend_chip(label: str, color: str) -> str:
    """Render one legend chip with a colored dot."""
    return (
        '<span class="legend-chip">'
        f'<span style="display:inline-block;width:0.72rem;height:0.72rem;'
        f'border-radius:999px;background:{escape(color)};margin-right:0.45rem;'
        'vertical-align:middle;"></span>'
        f"{escape(label)}</span>"
    )


def _build_lineage_html(
    *,
    lineage_graph: dict[str, Any],
    dataset_lookup: dict[str, dict[str, Any]],
    focused_dataset_id: str,
) -> str:
    """Build a PyVis graph with fixed medallion columns and dataset deep-links."""
    try:
        from pyvis.network import Network
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "The lineage page needs the optional dependency `pyvis`. "
            "Install project dependencies before opening this page."
        ) from exc

    network = Network(
        height="720px",
        width="100%",
        bgcolor="#ffffff",
        font_color="#17324d",
        directed=True,
    )
    network.barnes_hut(
        gravity=-1200,
        central_gravity=0.05,
        spring_length=220,
        spring_strength=0.03,
        damping=0.18,
    )

    nodes_by_layer: dict[str, list[dict[str, Any]]] = {layer: [] for layer in LAYER_ORDER}
    for node in lineage_graph.get("nodes", []):
        layer = str(node.get("layer") or "")
        if layer in nodes_by_layer:
            nodes_by_layer[layer].append(node)

    for layer in LAYER_ORDER:
        layer_nodes = sorted(
            nodes_by_layer[layer],
            key=lambda node: str(node.get("label") or node.get("node_id")),
        )
        for index, node in enumerate(layer_nodes):
            dataset_id = str(node.get("dataset_id") or "")
            dataset = dataset_lookup.get(dataset_id)
            is_focused = dataset_id == focused_dataset_id
            color = _node_color_for(dataset)
            border_width = 4 if is_focused else 2
            network.add_node(
                n_id=str(node["node_id"]),
                label=str(node["label"]),
                title=_build_node_title(node=node, dataset=dataset),
                color={
                    "background": color,
                    "border": "#17324d" if is_focused else "#516579",
                    "highlight": {"background": color, "border": "#0b6e4f"},
                },
                shape="box",
                font={"color": "#ffffff", "size": 18, "face": "Helvetica"},
                margin=14,
                borderWidth=border_width,
                x=LAYER_X_POSITIONS[layer],
                y=index * 135,
                fixed={"x": True, "y": True},
                physics=False,
                dataset_link=_build_dataset_link(dataset_id) if dataset else "",
            )

    for edge in lineage_graph.get("edges", []):
        network.add_edge(
            source=str(edge["from_node_id"]),
            to=str(edge["to_node_id"]),
            title=str(edge.get("transformation") or ""),
            label="",
            color={"color": "#8fa3b8", "highlight": "#0b6e4f"},
            arrows="to",
            width=2,
            smooth={"enabled": True, "type": "cubicBezier", "roundness": 0.2},
        )

    network.set_options(
        """
        {
          "interaction": {
            "hover": true,
            "navigationButtons": true,
            "keyboard": true
          },
          "layout": {
            "hierarchical": false
          },
          "physics": {
            "enabled": false
          }
        }
        """
    )

    html = network.generate_html(notebook=False)

    layer_labels = []
    for layer in LAYER_ORDER:
        left_position = 40 + (LAYER_X_POSITIONS[layer] / 8.7)
        layer_labels.append(
            f"""
            <div style="
                position:absolute;
                top:14px;
                left:{left_position:.0f}px;
                z-index:999;
                font-family:Helvetica, Arial, sans-serif;
                font-size:13px;
                font-weight:800;
                letter-spacing:0.08em;
                text-transform:uppercase;
                color:#4c6278;
                pointer-events:none;
            ">
                {escape(LAYER_LABELS[layer])}
            </div>
            """
        )

    return html.replace(
        "<body>",
        """
        <body style="margin:0; background:#ffffff;">
        <div style="position:relative; width:100%; height:720px; border-radius:22px; overflow:hidden; border:1px solid rgba(63,81,115,0.12); box-shadow:0 16px 36px rgba(63,81,115,0.10);">
        """
        + "".join(layer_labels),
    ).replace(
        "</body>",
        """
        <script type="text/javascript">
          if (typeof network !== "undefined" && typeof nodes !== "undefined") {
            network.on("click", function(params) {
              if (!params.nodes || params.nodes.length === 0) {
                return;
              }
              var clickedNode = nodes.get(params.nodes[0]);
              if (clickedNode && clickedNode.dataset_link) {
                window.parent.location.href = clickedNode.dataset_link;
              }
            });
          }
        </script>
        </div>
        </body>
        """,
    )


def _node_color_for(dataset: dict[str, Any] | None) -> str:
    """Pick a node color from dataset certification, or a neutral source color."""
    if dataset is None:
        return SOURCE_NODE_COLOR
    certification = str(dataset.get("certification") or "").lower()
    return CERTIFICATION_COLORS.get(certification, UNKNOWN_CERTIFICATION_COLOR)


def _build_node_title(*, node: dict[str, Any], dataset: dict[str, Any] | None) -> str:
    """Create the hover tooltip text for one node."""
    if dataset is None:
        return (
            f"{node['label']}\n"
            f"Layer: {node['layer']}\n"
            "External/source node"
        )
    return (
        f"{node['label']}\n"
        f"Layer: {node['layer']}\n"
        f"Dataset: {dataset['dataset_name']} ({dataset['dataset_id']})\n"
        f"Certification: {dataset['certification']}\n"
        "Click to open the dataset page"
    )


def _render_focus_context(
    *,
    lineage_graph: dict[str, Any],
    dataset_lookup: dict[str, dict[str, Any]],
    focused_dataset_id: str,
) -> None:
    """Render upstream and downstream context for the currently focused dataset."""
    focused_dataset = dataset_lookup.get(focused_dataset_id)
    if focused_dataset is None:
        render_empty_state(
            "The focused dataset was not found in the catalog.",
            "Choose another dataset from the URL or reseed the metastore so the catalog and lineage graph match.",
        )
        return

    upstream_nodes, downstream_nodes = _collect_neighbor_nodes(
        lineage_graph=lineage_graph,
        focused_dataset_id=focused_dataset_id,
    )

    top_columns = st.columns([2, 1, 1, 1])
    with top_columns[0]:
        st.markdown(
            f"""
            <div class="focus-card">
                <p class="focus-title">{escape(str(focused_dataset["dataset_name"]))}</p>
                <div class="focus-subtitle">
                    {escape(focused_dataset_id)} · certification {escape(str(focused_dataset["certification"]))}
                </div>
                <div class="focus-subtitle">{escape(str(focused_dataset.get("description") or "No description provided yet."))}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with top_columns[1]:
        st.metric("Upstream Nodes", len(upstream_nodes))
    with top_columns[2]:
        st.metric("Downstream Nodes", len(downstream_nodes))
    with top_columns[3]:
        st.metric(
            "Mapped Nodes",
            sum(
                1
                for node in lineage_graph.get("nodes", [])
                if str(node.get("dataset_id") or "") == focused_dataset_id
            ),
        )
    if st.button(
        "Open dataset page",
        key=f"open-lineage-focus-{focused_dataset_id}",
        width="stretch",
    ):
        open_dataset_page(focused_dataset_id)

    upstream_column, downstream_column = st.columns(2)
    with upstream_column:
        st.markdown("##### Upstream")
        if not upstream_nodes:
            render_empty_state(
                "No upstream nodes were recorded.",
                "This dataset currently appears at the start of its immediate lineage chain.",
            )
        else:
            for node in upstream_nodes:
                _render_neighbor_card(node, dataset_lookup, section_key="upstream")
    with downstream_column:
        st.markdown("##### Downstream")
        if not downstream_nodes:
            render_empty_state(
                "No downstream nodes were recorded.",
                "This dataset currently appears at the end of its immediate lineage chain.",
            )
        else:
            for node in downstream_nodes:
                _render_neighbor_card(node, dataset_lookup, section_key="downstream")


def _collect_neighbor_nodes(
    *,
    lineage_graph: dict[str, Any],
    focused_dataset_id: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return immediate upstream and downstream nodes for the focused dataset."""
    nodes_by_id = {
        str(node["node_id"]): node for node in lineage_graph.get("nodes", [])
    }
    focus_node_ids = {
        str(node["node_id"])
        for node in lineage_graph.get("nodes", [])
        if str(node.get("dataset_id") or "") == focused_dataset_id
    }

    upstream_ids: list[str] = []
    downstream_ids: list[str] = []
    for edge in lineage_graph.get("edges", []):
        from_node_id = str(edge["from_node_id"])
        to_node_id = str(edge["to_node_id"])
        if to_node_id in focus_node_ids and from_node_id not in upstream_ids:
            upstream_ids.append(from_node_id)
        if from_node_id in focus_node_ids and to_node_id not in downstream_ids:
            downstream_ids.append(to_node_id)

    upstream_nodes = [nodes_by_id[node_id] for node_id in upstream_ids if node_id in nodes_by_id]
    downstream_nodes = [
        nodes_by_id[node_id] for node_id in downstream_ids if node_id in nodes_by_id
    ]
    return upstream_nodes, downstream_nodes


def _render_neighbor_card(
    node: dict[str, Any],
    dataset_lookup: dict[str, dict[str, Any]],
    *,
    section_key: str,
) -> None:
    """Render one small card for an upstream or downstream node."""
    dataset_id = str(node.get("dataset_id") or "")
    dataset = dataset_lookup.get(dataset_id)
    subtitle = f"{node['node_id']} · layer {node['layer']}"
    if dataset is not None:
        subtitle = (
            f"{node['node_id']} · layer {node['layer']} · "
            f"certification {dataset['certification']}"
        )

    st.markdown(
        f"""
        <div class="focus-card">
            <p class="focus-title">{escape(str(node["label"]))}</p>
            <div class="focus-subtitle">{escape(subtitle)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if dataset is not None:
        if st.button(
            "Open dataset page",
            key=f"open-lineage-neighbor-{section_key}-{node['node_id']}",
            width="stretch",
        ):
            open_dataset_page(dataset_id)


def _build_dataset_link(dataset_id: str) -> str:
    """Return the deep-link to the dataset explorer page."""
    return f"./Dataset?dataset_id={quote(dataset_id)}"


main()
