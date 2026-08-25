import os
import time
from typing import Optional

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

# ── Configuration ────────────────────────────────────────────────────────────

GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://localhost:8080")
DEFAULT_REPOSITORY = os.environ.get("GATEWAY_REPOSITORY", "energy-repository")

st.set_page_config(
    page_title="Energy Systems Data Hub",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Palettes ─────────────────────────────────────────────────────────────────

DARK = {
    "deep": "#0d1420",
    "surface": "#111c2e",
    "card": "#162238",
    "hover": "#1c2d48",
    "accent": "#4d7dbf",
    "warm": "#08407e",
    "soft": "#3395ab",
    "gold": "#7a9dcf",
    "text": "#d4dde8",
    "text2": "#8aadcc",
    "muted": "#5a7a9a",
    "ok": "#818f42",
    "err": "#c55d57",
    "border": "#1e3158",
}

LIGHT = {
    "deep": "#f0f4f8",
    "surface": "#ffffff",
    "card": "#f7f9fb",
    "hover": "#e9eff7",
    "accent": "#215caf",
    "warm": "#08407e",
    "soft": "#007894",
    "gold": "#4d7dbf",
    "text": "#1a1a1a",
    "text2": "#444444",
    "muted": "#6f6f6f",
    "ok": "#627313",
    "err": "#b7352d",
    "border": "#d3deef",
}

# Theme is selected from session state before any rendering so CSS is injected
# with the correct palette on every rerun.
_dark_mode: bool = st.session_state.get("dark_mode", False)
P = DARK if _dark_mode else LIGHT

# ── Theme injection ──────────────────────────────────────────────────────────

st.markdown(
    f"""
<style>
/* ── ETH Design System  DINPro type stack ── */
html, body, [class*="main"], .stMarkdown, p, li, span, div,
.stButton > button, input, textarea, select,
[data-testid="stSelectbox"] > div {{
    font-family: "DINPro", "Helvetica Neue", helvetica, arial, sans-serif !important;
    -webkit-font-smoothing: antialiased;
}}
h1, h2, h3, h4, h5, h6,
[data-testid="stHeadingWithActionElements"] {{
    font-family: "DINPro", "Helvetica Neue", helvetica, arial, sans-serif !important;
    font-weight: bold;
    letter-spacing: -0.01em;
}}

/* ── app shell ── */
.stApp {{
    background: {P["deep"]};
}}
[data-testid="stSidebar"] {{
    background: {P["surface"]} !important;
    border-right: 1px solid {P["border"]} !important;
}}
[data-testid="stSidebar"] .stMarkdown p {{
    color: {P["text2"]};
    font-size: 0.875rem;
}}

/* ── tabs ETH underline style ── */
.stTabs [data-baseweb="tab-list"] {{
    gap: 0;
    background: transparent;
    padding: 0;
    border-radius: 0;
    border: none;
    border-bottom: 1px solid {P["border"]};
}}
.stTabs [data-baseweb="tab"] {{
    border-radius: 0;
    color: {P["muted"]};
    font-family: "DINPro", "Helvetica Neue", helvetica, arial, sans-serif !important;
    font-weight: 500;
    font-size: 0.9rem;
    padding: 0.75rem 1.25rem;
    background: transparent;
    border-bottom: 3px solid transparent;
    margin-bottom: -1px;
}}
.stTabs [aria-selected="true"] {{
    background: transparent !important;
    color: {P["accent"]} !important;
    border-bottom: 3px solid {P["accent"]} !important;
}}

/* ── metrics  ETH left-accent card ── */
[data-testid="stMetric"] {{
    background: {P["card"]};
    border: 1px solid {P["border"]};
    border-left: 4px solid {P["accent"]};
    border-radius: 0.25rem;
    padding: 1.25rem 1.5rem;
}}
[data-testid="stMetricValue"] {{
    font-family: "DINPro", "Helvetica Neue", helvetica, arial, sans-serif !important;
    font-size: 1.75rem !important;
    font-weight: bold;
    color: {P["text"]} !important;
}}
[data-testid="stMetricLabel"] {{
    color: {P["muted"]} !important;
    font-size: 0.8rem !important;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    font-weight: 500;
}}

/* ── data / forms ── */
[data-testid="stDataFrame"] {{
    border-radius: 0.25rem;
    overflow: hidden;
    border: 1px solid {P["border"]};
}}
.stButton > button {{
    border-radius: 0.25rem;
    border: 1px solid {P["accent"]};
    background: transparent;
    color: {P["accent"]};
    font-family: "DINPro", "Helvetica Neue", helvetica, arial, sans-serif !important;
    font-weight: 500;
    padding: 0.5rem 1rem;
    transition: background 0.15s ease, color 0.15s ease;
}}
.stButton > button:hover {{
    background: {P["accent"]};
    border-color: {P["accent"]};
    color: #ffffff;
}}
.stButton [data-testid="baseButton-primary"] {{
    background: {P["accent"]};
    border-color: {P["accent"]};
    color: #ffffff;
}}
.stButton [data-testid="baseButton-primary"]:hover {{
    background: {P["warm"]};
    border-color: {P["warm"]};
}}
[data-testid="stExpander"] {{
    border: 1px solid {P["border"]} !important;
    border-radius: 0.25rem !important;
    background: {P["surface"]} !important;
}}
.stTextArea textarea {{
    font-family: "JetBrains Mono", "SF Mono", "Fira Code", monospace !important;
    font-size: 0.8125rem !important;
    line-height: 1.6 !important;
    background: {P["deep"]} !important;
    border: 1px solid {P["border"]} !important;
    border-radius: 0.25rem !important;
    color: {P["text"]} !important;
    padding: 1rem !important;
}}
.stTextInput input {{
    border-radius: 0.25rem !important;
    border: 1px solid {P["border"]} !important;
    background: {P["surface"]} !important;
    color: {P["text"]} !important;
}}
.stTextInput input:focus {{
    border-color: {P["accent"]} !important;
    box-shadow: 0 0 0 2px {P["accent"]}26 !important;
}}

/* ── header  ETH editorial anchor ── */
.db-header {{
    padding: 1rem 0 1.25rem 0;
    border-bottom: 3px solid {P["accent"]};
    margin-bottom: 1.5rem;
}}
.db-header h1 {{
    font-family: "DINPro", "Helvetica Neue", helvetica, arial, sans-serif !important;
    font-size: 1.875rem;
    font-weight: bold;
    color: {P["text"]};
    margin: 0 0 0.25rem 0;
    letter-spacing: -0.01em;
}}
.db-header .sub {{
    font-size: 0.9375rem;
    color: {P["muted"]};
    font-weight: normal;
    margin: 0;
}}
.db-header .bar {{
    display: none;
}}

/* ── status indicators ── */
.status-dot {{
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    margin-right: 6px;
    vertical-align: middle;
}}
.status-dot.on {{
    background: {P["ok"]};
}}
.status-dot.off {{
    background: {P["err"]};
}}

/* ── divider ── */
.soft-hr {{
    border: none;
    border-top: 1px solid {P["border"]};
    margin: 1.25rem 0;
}}

/* ── empty state ── */
.empty {{
    text-align: center;
    padding: 2.5rem 1.5rem;
    color: {P["muted"]};
    background: {P["card"]};
    border: 1px solid {P["border"]};
    border-radius: 0.25rem;
}}
.empty .ico {{ font-size: 2rem; margin-bottom: 0.75rem; opacity: 0.5; }}
.empty h3 {{
    font-family: "DINPro", "Helvetica Neue", helvetica, arial, sans-serif !important;
    color: {P["text2"]};
    font-size: 1.125rem;
    font-weight: bold;
    margin-bottom: 0.4rem;
}}
.empty p {{
    font-size: 0.9rem;
    line-height: 1.6;
    max-width: 440px;
    margin: 0 auto;
}}

/* ── chrome ── */
#MainMenu {{visibility: hidden;}}
footer {{visibility: hidden;}}
::-webkit-scrollbar {{ width: 5px; height: 5px; }}
::-webkit-scrollbar-track {{ background: {P["deep"]}; }}
::-webkit-scrollbar-thumb {{ background: {P["border"]}; border-radius: 0; }}
::-webkit-scrollbar-thumb:hover {{ background: {P["accent"]}; }}
</style>
""",
    unsafe_allow_html=True,
)


# ── Helpers ──────────────────────────────────────────────────────────────────


def _repo_headers() -> dict:
    """X-CESDH-Repository is mandatory on every gateway call — every catalog/search
    view is scoped to the project selected in the sidebar (see 'Project' section)."""
    return {"X-CESDH-Repository": st.session_state.get("repository", DEFAULT_REPOSITORY)}


def _warm_retry(make_request) -> requests.Response:
    """Call make_request() with one retry on a 503 (backend cold start — e.g.
    Ollama loading its model, or Fuseki briefly overloaded during that load)
    before giving up."""
    for attempt in range(2):
        resp = make_request()
        if resp.status_code == 503 and attempt == 0:
            st.warning("Backend is warming up (cold start) — retrying…")
            time.sleep(3)
            continue
        return resp
    return resp


def _catalog_get(
    path: str, params: Optional[dict] = None, repository_override: Optional[str] = None
) -> list:
    """GET a gateway endpoint. Pass repository_override to scope this one call to a
    specific repository regardless of the sidebar's global selection (used by the
    Catalog tab's own repository filter); omit it for the /catalog/datasets/all
    aggregate, which needs no X-CESDH-Repository header at all."""
    headers = {"X-CESDH-Repository": repository_override} if repository_override else _repo_headers()
    try:
        resp = _warm_retry(
            lambda: requests.get(f"{GATEWAY_URL}{path}", params=params, headers=headers, timeout=15)
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        st.error(f"Catalog API error ({path}): {exc}")
        return []


@st.cache_data(ttl=30)
def _list_repositories() -> list[str]:
    """All provisioned LakeFS repositories, for the Catalog tab's repository dropdown."""
    try:
        resp = requests.get(f"{GATEWAY_URL}/repositories", timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return []


def sparql(query: str) -> list[dict]:
    try:
        resp = _warm_retry(
            lambda: requests.post(
                f"{GATEWAY_URL}/search/sparql",
                json={"query": query},
                headers=_repo_headers(),
                timeout=15,
            )
        )
        resp.raise_for_status()
        return resp.json().get("results", [])
    except Exception as exc:
        st.error(f"Gateway unreachable: {exc}")
        return []


def _gateway_up() -> bool:
    """Cheap liveness probe. Streamlit reruns the whole script on every widget
    interaction, so this fires often — it must never hit an LLM-backed endpoint
    (previously /search, which invokes Ollama on every rerun and, combined with
    the 3s client-side timeout here, left abandoned inference calls piling up
    server-side)."""
    try:
        requests.get(f"{GATEWAY_URL}/health", timeout=3)
        return True
    except Exception:
        return False


def _theme_fig(fig):
    fig.update_layout(
        plot_bgcolor=P["card"],
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(
            family="DINPro, Helvetica Neue, helvetica, arial, sans-serif",
            color=P["text2"],
            size=13,
        ),
        title_font=dict(
            family="DINPro, Helvetica Neue, helvetica, arial, sans-serif",
            color=P["text"],
            size=15,
            weight="bold",
        ),
        margin=dict(l=40, r=20, t=50, b=40),
        xaxis=dict(gridcolor=P["border"], zerolinecolor=P["border"]),
        yaxis=dict(gridcolor=P["border"], zerolinecolor=P["border"]),
        colorway=[P["accent"], P["soft"], P["gold"], P["ok"], P["warm"]],
    )
    return fig


# ── Sidebar ──────────────────────────────────────────────────────────────────

gw_ok = _gateway_up()

with st.sidebar:
    st.toggle("Dark mode", value=_dark_mode, key="dark_mode")

    st.markdown('<hr class="soft-hr">', unsafe_allow_html=True)
    st.markdown("### Project")
    st.text_input(
        "Repository",
        value=st.session_state.get("repository", DEFAULT_REPOSITORY),
        key="repository",
        help=(
            "Every research project has its own isolated LakeFS repository and "
            "dedicated MinIO bucket. All views below are scoped to this repository "
            "via the X-CESDH-Repository header — switch it to browse another project."
        ),
    )

    st.markdown('<hr class="soft-hr">', unsafe_allow_html=True)
    st.markdown("### Platform")
    dot = "on" if gw_ok else "off"
    label = "Gateway connected" if gw_ok else "Gateway offline"
    st.markdown(
        f'<p><span class="status-dot {dot}"></span>{label}</p>',
        unsafe_allow_html=True,
    )

    _tc = sparql(
        "SELECT (COUNT(*) AS ?triples) WHERE { "
        "GRAPH <http://energy.ethz.ch/graph/catalog> { ?s ?p ?o } }"
    )
    triple_count = int(_tc[0]["triples"]) if _tc else 0
    st.metric("Catalog Triples", f"{triple_count:,}")

    st.markdown('<hr class="soft-hr">', unsafe_allow_html=True)
    st.markdown("**Quick links**")
    st.markdown(f"- [Gateway API docs]({GATEWAY_URL}/docs)")
    st.markdown("- [User Guide](http://localhost:8008/user_guide/)")
    st.markdown(
        "- [SDK Reference](http://localhost:8008/reference/api_and_sdk_reference/)"
    )


# ── Header ───────────────────────────────────────────────────────────────────

st.markdown(
    """
<div class="db-header">
    <h1>Energy Systems Data Hub</h1>
    <p class="sub">A unified workspace for energy system datasets, grid models and scenario tracking</p>
    <div class="bar"></div>
</div>
""",
    unsafe_allow_html=True,
)


# ── Load dataset inventory (reused by metrics + tab 1) ──────────────────────

_DS_QUERY = """\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?title ?format ?validationStatus ?issued ?owner ?branch ?storedIn ?fileSize WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             dcat:format ?format ;
             energy:validationStatus ?validationStatus ;
             dcat:issued ?issued ;
             prov:wasAttributedTo ?owner ;
             energy:lakefsBranch ?branch ;
             energy:storedIn ?storedIn .
    OPTIONAL { ?dataset energy:fileSize ?fileSize . }
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} ORDER BY DESC(?issued)"""

ds_rows = sparql(_DS_QUERY)

n_datasets = len(ds_rows)
n_formats = len({r.get("format", "") for r in ds_rows}) if ds_rows else 0
n_branches = len({r.get("branch", "") for r in ds_rows}) if ds_rows else 0
latest = ds_rows[0].get("issued", "-")[:10] if ds_rows else "-"


# ── Summary metrics ──────────────────────────────────────────────────────────

c1, c2, c3, c4 = st.columns(4)
c1.metric("Active Datasets", n_datasets)
c2.metric("File Formats", n_formats)
c3.metric("Branches", n_branches)
c4.metric("Latest Upload", latest)


# ── Tabs ─────────────────────────────────────────────────────────────────────

tab_cat, tab_ds, tab_cls, tab_scen, tab_sparql = st.tabs(
    ["Catalog", "Datasets", "Entity Classes", "Scenarios", "Query Console"]
)


# ── Tab 0 - Catalog (faceted discovery) ─────────────────────────────────────

with tab_cat:
    st.subheader("Browse the Catalog")
    st.caption("Filter datasets by branch, format or entity class")

    col_filters, col_results = st.columns([1, 3], gap="large")

    with col_filters:
        st.markdown("**Filters**")

        repo_options = ["All Repositories"] + _list_repositories()
        sidebar_repo = st.session_state.get("repository", DEFAULT_REPOSITORY)
        default_repo_idx = (
            repo_options.index(sidebar_repo) if sidebar_repo in repo_options else 0
        )
        selected_repo = st.selectbox(
            "Repository",
            repo_options,
            index=default_repo_idx,
            key="cat_repo",
            help=(
                "Browse a single project repository, or merge datasets across "
                "every provisioned repository with 'All Repositories'."
            ),
        )
        cat_all_mode = selected_repo == "All Repositories"

        branches = _catalog_get("/catalog/branches")
        branch_names = ["All branches"] + [b["branch"] for b in branches]
        selected_branch = st.selectbox("Branch", branch_names, key="cat_branch")

        fmt_options = ["All formats", "yaml", "json", "csv", "hdf5", "datapackage"]
        selected_fmt = st.selectbox("Format", fmt_options, key="cat_fmt")

        entity_classes = _catalog_get("/catalog/entity-classes")
        cls_names = ["All classes"] + [c["class_name"] for c in entity_classes]
        selected_cls = st.selectbox("Entity class", cls_names, key="cat_cls")

        cat_limit = st.number_input(
            "Max results",
            min_value=10,
            max_value=500,
            value=100,
            step=10,
            key="cat_limit",
        )

        apply = st.button("Apply filters", type="primary", use_container_width=True)
        if st.button("Reset", use_container_width=True):
            for k in ["cat_repo", "cat_branch", "cat_fmt", "cat_cls", "cat_limit", "cat_results"]:
                st.session_state.pop(k, None)
            st.rerun()

    with col_results:
        run_query = apply or "cat_results" not in st.session_state

        if run_query:
            params: dict = {"limit": int(cat_limit)}
            if selected_branch != "All branches":
                params["branch"] = selected_branch
            if selected_fmt != "All formats":
                params["format"] = selected_fmt
            if selected_cls != "All classes":
                params["entity_class"] = selected_cls

            if cat_all_mode:
                datasets = _catalog_get("/catalog/datasets/all", params=params)
            else:
                datasets = _catalog_get(
                    "/catalog/datasets", params=params, repository_override=selected_repo
                )
            st.session_state["cat_results"] = datasets
        else:
            datasets = st.session_state.get("cat_results", [])

        if datasets:
            # Explicit dtypes before handing off to st.dataframe: mixed-type
            # object columns (e.g. file_size_kb mixing None and int) force
            # pyarrow to infer a type at serialization time, a defensive
            # measure against the dashboard's PyArrow/Streamlit ABI mismatch
            # (see dashboard/requirements.txt) rather than a proven fix on its
            # own.
            cat_df = pd.DataFrame(datasets).copy()
            cat_df["entity_classes"] = cat_df["entity_classes"].apply(
                lambda v: ", ".join(v) if isinstance(v, list) else str(v)
            )
            if "file_size_kb" in cat_df.columns:
                cat_df["file_size_kb"] = pd.to_numeric(
                    cat_df["file_size_kb"], errors="coerce"
                )
            for col in (
                "dataset_id", "title", "repository", "format", "branch",
                "owner", "uploaded", "validation_status",
            ):
                if col in cat_df.columns:
                    cat_df[col] = cat_df[col].astype(str)
            display_cols = [
                "dataset_id",
                "title",
                "repository",
                "format",
                "branch",
                "owner",
                "uploaded",
                "validation_status",
                "file_size_kb",
            ]
            if not cat_all_mode:
                display_cols.remove("repository")
            display_cols = [c for c in display_cols if c in cat_df.columns]
            col_labels = {
                "dataset_id": "Dataset ID",
                "title": "Title",
                "repository": "Repository",
                "format": "Format",
                "branch": "Branch",
                "owner": "Owner",
                "uploaded": "Uploaded",
                "validation_status": "Validation",
                "file_size_kb": "Size (KB)",
            }

            selection = st.dataframe(
                cat_df.rename(columns=col_labels)[
                    list(col_labels[c] for c in display_cols)
                ],
                use_container_width=True,
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
                key="cat_table",
            )

            selected_rows = (
                selection.selection.get("rows", [])
                if hasattr(selection, "selection")
                else []
            )
            if selected_rows:
                row_idx = selected_rows[0]
                row = datasets[row_idx]
                did = row["dataset_id"]

                st.markdown('<hr class="soft-hr">', unsafe_allow_html=True)
                st.markdown(f"**Selected:** `{did}` - {row.get('title', '')}")

                classes_str = "\n".join(
                    f"# {cls}" for cls in row.get("entity_classes", [])
                )
                # In "All Repositories" mode each row carries its own source
                # repository — use that, not the sidebar's current selection.
                repo = row.get("repository") or st.session_state.get(
                    "repository", DEFAULT_REPOSITORY
                )
                fmt = row.get("format", "")
                is_large = fmt in ("hdf5", "datapackage")
                if is_large:
                    download_line = (
                        f'path = cesdh.download_to_file("{did}", destination=".", repository="{repo}")\n'
                        f"# file saved to disk. Use h5py, pandas or frictionless to open"
                    )
                else:
                    download_line = (
                        f'df = cesdh.download_to_dataframe("{did}", repository="{repo}")\ndf.head()'
                    )
                classes_part = f"\n{classes_str}\n" if classes_str else "\n"
                snippet = (f"import cesdh\n{classes_part}{download_line}").strip()

                st.markdown("**SDK snippet**")
                st.code(snippet, language="python")
            else:
                st.caption(
                    f"{len(datasets)} dataset(s) - click a row to generate an SDK snippet"
                )
        else:
            st.markdown(
                '<div class="empty"><div class="ico">🔍</div>'
                "<h3>No datasets match</h3>"
                "<p>Try adjusting the filters or click Apply to load the full catalog.</p></div>",
                unsafe_allow_html=True,
            )


# ── Tab 1 - Dataset inventory ────────────────────────────────────────────────

with tab_ds:
    st.subheader("Ingested Datasets")

    if ds_rows:
        df = pd.DataFrame(ds_rows)
        df["owner"] = df["owner"].str.replace(r".*agent_", "", regex=True)
        df["dataset_id"] = df["dataset"].str.replace(r".*#", "", regex=True)
        df["size_kb"] = (
            pd.to_numeric(df.get("fileSize", pd.Series(dtype=float)), errors="coerce")
            // 1024
        )

        search = st.text_input(
            "Filter",
            placeholder="Search by title, owner or format…",
            label_visibility="collapsed",
        )
        if search:
            mask = df.apply(
                lambda row: search.lower() in str(row.values).lower(), axis=1
            )
            df = df[mask]

        col_map = {
            "dataset_id": "Dataset ID",
            "title": "Title",
            "format": "Format",
            "validationStatus": "Validation",
            "issued": "Uploaded",
            "owner": "Owner",
            "branch": "Branch",
            "size_kb": "Size (KB)",
        }
        st.dataframe(
            df.rename(columns=col_map)[list(col_map.values())],
            use_container_width=True,
            hide_index=True,
        )
        st.caption(f"{len(df)} dataset(s) shown")
    else:
        st.markdown(
            '<div class="empty"><div class="ico">📦</div>'
            "<h3>No datasets yet</h3>"
            "<p>Upload your first model through the SDK:<br>"
            '<code>client.upload_model("scenario.yaml", owner="you")</code></p></div>',
            unsafe_allow_html=True,
        )


# ── Tab 2 - Entity class breakdown ──────────────────────────────────────────

with tab_cls:
    st.subheader("CESDM Entity Classes")
    st.caption("Distribution of entity classes across all active datasets")

    cls_rows = sparql("""\
PREFIX energy: <http://energy.ethz.ch/schema#>
SELECT ?cls (COUNT(DISTINCT ?dataset) AS ?datasetCount) WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:containsEntityClass ?cls .
  }
} GROUP BY ?cls ORDER BY DESC(?datasetCount)""")

    if cls_rows:
        cdf = pd.DataFrame(cls_rows)
        cdf["datasetCount"] = pd.to_numeric(cdf["datasetCount"], errors="coerce")

        fig = px.bar(
            cdf,
            x="cls",
            y="datasetCount",
            labels={"cls": "Entity Class", "datasetCount": "Datasets"},
        )
        _theme_fig(fig)
        fig.update_traces(marker_color=P["accent"], marker_line_width=0)
        fig.update_layout(xaxis_tickangle=-35)
        st.plotly_chart(fig, use_container_width=True)

        with st.expander("View as table"):
            st.dataframe(
                cdf.rename(columns={"cls": "Entity Class", "datasetCount": "Datasets"}),
                use_container_width=True,
                hide_index=True,
            )
    else:
        st.markdown(
            '<div class="empty"><div class="ico">🧬</div>'
            "<h3>No entity classes indexed</h3>"
            "<p>Entity class data appears after uploading and shredding CESDM models.</p></div>",
            unsafe_allow_html=True,
        )


# ── Tab 3 - Scenario grouping ───────────────────────────────────────────────

with tab_scen:
    st.subheader("Datasets by Scenario")
    st.caption("Grouped by parent scenario assignment")

    scn_rows = sparql("""\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX prov:   <http://www.w3.org/ns/prov#>
SELECT ?scenario ?dataset ?title ?issued ?owner WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             dcat:issued ?issued ;
             prov:wasAttributedTo ?owner .
    OPTIONAL { ?dataset energy:belongsToScenario ?scenario . }
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} ORDER BY ?scenario DESC(?issued)""")

    if scn_rows:
        sdf = pd.DataFrame(scn_rows)
        sdf["owner"] = sdf["owner"].str.replace(r".*agent_", "", regex=True)
        if "scenario" not in sdf.columns:
            sdf["scenario"] = None
        sdf["scenario"] = (
            sdf["scenario"].fillna("Ungrouped").str.replace(r".*#", "", regex=True)
        )

        for scenario, group in sdf.groupby("scenario"):
            with st.expander(
                f"**{scenario}** - {len(group)} dataset(s)", expanded=False
            ):
                st.dataframe(
                    group[["title", "issued", "owner"]].rename(
                        columns={
                            "title": "Title",
                            "issued": "Uploaded",
                            "owner": "Owner",
                        }
                    ),
                    use_container_width=True,
                    hide_index=True,
                )
    else:
        st.markdown(
            '<div class="empty"><div class="ico">📊</div>'
            "<h3>No scenarios found</h3>"
            "<p>Scenario groupings appear when datasets carry "
            "<code>belongsToScenario</code> metadata.</p></div>",
            unsafe_allow_html=True,
        )


# ── Tab 4 - SPARQL console ──────────────────────────────────────────────────

_DEFAULT_Q = """\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?title ?branch WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             energy:lakefsBranch ?branch .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} LIMIT 20"""

with tab_sparql:
    st.subheader("SPARQL Query Console")
    st.caption("Run queries directly against the knowledge graph")

    ex1, ex2, ex3, _ = st.columns([1, 1, 1, 2])
    with ex1:
        if st.button("List datasets", use_container_width=True):
            st.session_state["cq"] = _DEFAULT_Q
    with ex2:
        if st.button("Count triples", use_container_width=True):
            st.session_state["cq"] = (
                "SELECT (COUNT(*) AS ?count) WHERE {\n"
                "  GRAPH <http://energy.ethz.ch/graph/catalog> { ?s ?p ?o }\n}"
            )
    with ex3:
        if st.button("Entity classes", use_container_width=True):
            st.session_state["cq"] = (
                "PREFIX energy: <http://energy.ethz.ch/schema#>\n\n"
                "SELECT ?cls (COUNT(?dataset) AS ?n) WHERE {\n"
                "  GRAPH <http://energy.ethz.ch/graph/catalog> {\n"
                "    ?dataset energy:containsEntityClass ?cls .\n"
                "  }\n} GROUP BY ?cls ORDER BY DESC(?n)"
            )

    cq = st.text_area(
        "Query",
        value=st.session_state.get("cq", _DEFAULT_Q),
        height=240,
        label_visibility="collapsed",
    )

    if st.button("Run Query", type="primary"):
        with st.spinner("Querying…"):
            try:
                resp = requests.post(
                    f"{GATEWAY_URL}/search/sparql",
                    json={"query": cq},
                    headers=_repo_headers(),
                    timeout=30,
                )
                resp.raise_for_status()
                rows = resp.json().get("results", [])
                if rows:
                    st.dataframe(pd.DataFrame(rows), use_container_width=True)
                    st.caption(f"{len(rows)} row(s) returned")
                else:
                    st.info("Query returned no results.")
            except requests.exceptions.HTTPError as exc:
                st.error(f"HTTP {exc.response.status_code}: {exc.response.text[:300]}")
            except Exception as exc:
                st.error(f"Connection error: {exc}")
