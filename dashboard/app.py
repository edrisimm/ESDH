from __future__ import annotations

import os
import re
import time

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
    """X-CESDH-Repository is mandatory on every gateway call - every catalog/search
    view is scoped to the project selected in the sidebar (see 'Project' section)."""
    return {
        "X-CESDH-Repository": st.session_state.get("repository", DEFAULT_REPOSITORY)
    }


def _warm_retry(make_request) -> requests.Response:
    """Call make_request() with one retry on a 503 (backend cold start - e.g.
    Ollama loading its model, or Fuseki briefly overloaded during that load)
    before giving up."""
    for attempt in range(2):
        resp = make_request()
        if resp.status_code == 503 and attempt == 0:
            st.warning("Backend is warming up (cold start) - retrying…")
            time.sleep(3)
            continue
        return resp
    return resp


# Endpoints that intentionally span every repository and take no scope header.
_UNSCOPED_PATHS = ("/catalog/datasets/all",)

# Mirrors the gateway's valid_repository dependency: a bucket-safe name.
_REPO_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_REPO_RULE = "lowercase letters, digits and hyphens only (e.g. my-project)"


def _valid_repository_name(name: str) -> bool:
    return bool(_REPO_NAME_RE.match(name or ""))


def _catalog_get(
    path: str, params: dict | None = None, repository_override: str | None = None
) -> list:
    """GET a gateway endpoint. Pass repository_override to scope this one call to a
    specific repository regardless of the sidebar's global selection (used by the
    Catalog tab's own repository filter); omit it for the /catalog/datasets/all
    aggregate, which needs no X-CESDH-Repository header at all."""
    if path in _UNSCOPED_PATHS:
        # /catalog/datasets/all deliberately spans every repository and takes no
        # X-CESDH-Repository header.
        headers: dict = {}
    else:
        repo = repository_override or st.session_state.get(
            "repository", DEFAULT_REPOSITORY
        )
        if not _valid_repository_name(repo):
            # The sidebar already shows one clear error. Calling out anyway would
            # stack a 422 banner per tab for the same single mistake.
            return []
        headers = {"X-CESDH-Repository": repo}
    try:
        resp = _warm_retry(
            lambda: requests.get(
                f"{GATEWAY_URL}{path}", params=params, headers=headers, timeout=15
            )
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


def sparql(
    query: str, *, repository: str | None = None, quiet: bool = False, timeout: int = 15
) -> list[dict]:
    """POST /search/sparql, scoped to the sidebar repository unless overridden.

    Every gateway call needs X-CESDH-Repository; without it the endpoint returns
    422. `quiet=True` suppresses the red error banner for calls whose failure is
    already handled by an empty state.
    """
    repo = repository or st.session_state.get("repository", DEFAULT_REPOSITORY)
    if not _valid_repository_name(repo):
        return []  # see _catalog_get: one sidebar error, not one banner per call
    headers = {"X-CESDH-Repository": repo}
    try:
        resp = _warm_retry(
            lambda: requests.post(
                f"{GATEWAY_URL}/search/sparql",
                json={"query": query},
                headers=headers,
                timeout=timeout,
            )
        )
        resp.raise_for_status()
        return resp.json().get("results", [])
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code
        if status == 422:
            # Malformed repository name - the sidebar already explains the rule.
            if not quiet:
                st.error(
                    f"Repository name '{st.session_state.get('repository', '')}' was "
                    "rejected by the gateway (422). See the sidebar for the naming rule."
                )
        elif not quiet:
            st.error(f"Query failed (HTTP {status}): {exc.response.text[:200]}")
        return []
    except Exception as exc:
        if not quiet:
            st.error(f"Gateway unreachable: {exc}")
        return []


def _safe_dataframe(
    rows: list[dict],
    label_map: dict | None = None,
    numeric: tuple[str, ...] = (),
) -> pd.DataFrame:
    """Build a DataFrame with explicit dtypes before it reaches st.dataframe.

    pyarrow is pinned to a release contemporaneous with streamlit==1.35.0 (see
    dashboard/requirements.txt); handing it a mixed-type object column - a
    fileSize that is sometimes None and sometimes an integer literal - lets it
    infer a type at serialization time, which is the suspected cause of the
    silent exit-139 segfaults. Coerce here, once, for every table in the app.
    """
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    for col in df.columns:
        if col in numeric:
            df[col] = pd.to_numeric(df[col], errors="coerce")
            continue
        df[col] = (
            df[col]
            .apply(lambda v: ", ".join(map(str, v)) if isinstance(v, (list, tuple)) else v)
            .fillna("")
            .astype(str)
        )
    if label_map:
        keep = [c for c in label_map if c in df.columns]
        df = df[keep].rename(columns=label_map)
    return df


def _csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


@st.cache_data(ttl=30)
def _repository_dataset_counts() -> tuple[dict[str, int], bool]:
    """Active dataset count per repository, from one unscoped aggregate call.

    Returns (counts, truncated). /catalog/datasets/all caps at 1000 rows, so
    `truncated` says whether the counts are a floor rather than a total.
    """
    try:
        resp = requests.get(
            f"{GATEWAY_URL}/catalog/datasets/all", params={"limit": 1000}, timeout=20
        )
        resp.raise_for_status()
        rows = resp.json()
    except Exception:
        return {}, False
    counts: dict[str, int] = {}
    for row in rows:
        repo = row.get("repository") or "(unknown)"
        counts[repo] = counts.get(repo, 0) + 1
    return counts, len(rows) >= 1000


def _download_dataset(dataset_id: str, repository: str) -> bytes | None:
    """Fetch a dataset's bytes through the gateway. Never touches LakeFS/MinIO."""
    try:
        resp = _warm_retry(
            lambda: requests.get(
                f"{GATEWAY_URL}/datasets/{dataset_id}/download",
                headers={"X-CESDH-Repository": repository},
                timeout=60,
            )
        )
        resp.raise_for_status()
        return resp.content
    except Exception as exc:
        st.error(f"Download failed for {dataset_id}: {exc}")
        return None


def _empty_state(icon: str, title: str, body: str) -> None:
    st.markdown(
        f'<div class="empty"><div class="ico">{icon}</div>'
        f"<h3>{title}</h3><p>{body}</p></div>",
        unsafe_allow_html=True,
    )


def _casual_hint() -> None:
    """One-line redirect for the user who only wants to download a file."""
    st.caption(
        "If you just want to find and download a dataset, use the **Catalog** tab "
        "or **Find a dataset** on the Datasets tab - neither needs SPARQL."
    )


def _no_data_hint(context: str = "") -> None:
    """Empty state that names the active repository instead of showing a raw 422."""
    repo = st.session_state.get("repository", DEFAULT_REPOSITORY)
    counts, _ = _repository_dataset_counts()
    populated = sorted(
        ((r, n) for r, n in counts.items() if n and r != repo),
        key=lambda kv: -kv[1],
    )[:5]
    body = f"No data in repository <code>{repo}</code> yet."
    if context:
        body += f" {context}"
    if populated:
        listed = ", ".join(f"<code>{r}</code> ({n})" for r, n in populated)
        body += f"<br><br>Repositories that do have data: {listed}.<br>Switch with <b>Active repository</b> in the sidebar."
    _empty_state("📭", "Nothing to show", body)
    _casual_hint()


def _gateway_up() -> bool:
    """Cheap liveness probe. Streamlit reruns the whole script on every widget
    interaction, so this fires often - it must never hit an LLM-backed endpoint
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
    st.markdown("### Active repository")

    # The default repository is often empty on a fresh stack, which made every
    # non-Catalog tab render its empty state and read as "broken". Offer the
    # provisioned repositories directly, annotated with their dataset count, so
    # an empty selection is visibly a choice rather than a failure.
    _counts, _truncated = _repository_dataset_counts()
    _known = _list_repositories()
    _current = st.session_state.get("repository", DEFAULT_REPOSITORY)
    _OTHER = "Other (type a name)…"
    _options = _known + [_OTHER]

    def _repo_label(name: str) -> str:
        if name == _OTHER:
            return name
        n = _counts.get(name, 0)
        return f"{name}  ({n} dataset{'s' if n != 1 else ''})"

    _idx = _options.index(_current) if _current in _options else len(_options) - 1
    _picked = st.selectbox(
        "Project",
        _options,
        index=_idx,
        format_func=_repo_label,
        key="repo_select",
        help=(
            "All data access is scoped to this project. Switch here to browse a "
            "different one. Every gateway call carries it as the "
            "X-CESDH-Repository header."
        ),
    )
    if _picked == _OTHER:
        _picked = st.text_input(
            "Repository name",
            value=_current if _current not in _known else "",
            key="repo_manual",
            placeholder="my-project",
            help=f"Naming rule: {_REPO_RULE}.",
        ).strip()

    # Single source of truth for _repo_headers(); no widget owns this key.
    st.session_state["repository"] = _picked or DEFAULT_REPOSITORY
    _active = st.session_state["repository"]

    if not _valid_repository_name(_active):
        st.error(f"Invalid repository name - use {_REPO_RULE}.")
    elif _counts and _counts.get(_active, 0) == 0:
        st.warning(f"'{_active}' has no datasets yet.")
    if _truncated:
        st.caption("Counts cover the first 1000 datasets across all repositories.")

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

if not gw_ok:
    st.error(
        "Gateway is unreachable. Start the stack with `docker compose up -d`, "
        "then reload this page."
    )

with st.expander("About this workspace - what each tab is for"):
    st.markdown(
        """
The **Energy Systems Data Hub** stores energy research data three ways at once:
versioned bytes in LakeFS, objects in MinIO, and a queryable RDF catalog in
Fuseki. Everything below reads through the gateway API.

Every view is scoped to the **active repository** chosen in the sidebar - that is
the project boundary. A repository with no datasets shows an empty state; it is
not an error.

| Tab | Who it is for | What it does |
|---|---|---|
| **Catalog** | Everyone | Faceted browsing by branch, format and entity class. Can span every repository at once. |
| **Datasets** | Everyone | The full inventory of the active repository, plus keyword search and direct download. |
| **Entity Classes** | Modellers | Which CESDM classes appear across datasets, and which datasets contain them. |
| **Scenarios** | Modellers | Datasets grouped by the scenario they belong to. |
| **Query Console** | Power users | Free-form SPARQL against the catalog graph. |

**Just want a file?** Use **Catalog** or **Find a dataset** on the Datasets tab.
Neither requires SPARQL.
"""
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
            for k in [
                "cat_repo",
                "cat_branch",
                "cat_fmt",
                "cat_cls",
                "cat_limit",
                "cat_results",
            ]:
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
                    "/catalog/datasets",
                    params=params,
                    repository_override=selected_repo,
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
                "dataset_id",
                "title",
                "repository",
                "format",
                "branch",
                "owner",
                "uploaded",
                "validation_status",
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
                # repository - use that, not the sidebar's current selection.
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
                    download_line = f'df = cesdh.download_to_dataframe("{did}", repository="{repo}")\ndf.head()'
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

def _sparql_literal(value: str) -> str:
    """Escape a user string for safe interpolation into a SPARQL string literal."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _make_search_query(terms: str, limit: int = 50) -> str:
    """Keyword search over the catalog: every term must match some field.

    No repository clause is written here - inject_repo_filter() adds
    `?dataset energy:inRepository "..."` to the GRAPH block on the gateway side,
    and duplicating it would double-scope the query into an empty result.
    """
    fields = ("?title", "?format", "?branch", "?owner", "?keyword")
    clauses = []
    for term in [t for t in terms.lower().split() if t][:6]:
        esc = _sparql_literal(term)
        ors = " || ".join(f'CONTAINS(LCASE(STR({f})), "{esc}")' for f in fields)
        clauses.append(f"    FILTER({ors})")
    return f"""PREFIX dcat:    <http://www.w3.org/ns/dcat#>
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX prov:    <http://www.w3.org/ns/prov#>
PREFIX energy:  <http://energy.ethz.ch/schema#>
SELECT DISTINCT ?dataset_id ?title ?format ?branch ?owner ?issued WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    ?dataset a dcat:Dataset ;
             dcterms:identifier ?dataset_id ;
             dcat:title ?title ;
             dcat:format ?format ;
             dcat:issued ?issued ;
             energy:lakefsBranch ?branch ;
             prov:wasAttributedTo ?owner .
    OPTIONAL {{ ?dataset dcat:keyword ?keyword . }}
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?newer . }}
{chr(10).join(clauses)}
  }}
}} ORDER BY DESC(?issued) LIMIT {limit}"""


with tab_ds:
    st.subheader("Ingested Datasets")

    active_repo = st.session_state.get("repository", DEFAULT_REPOSITORY)

    # ── Fix B - casual entry point: search, pick, download. No SPARQL. ───────
    with st.expander("🔎 Find a dataset (no SPARQL required)", expanded=not ds_rows):
        st.caption(
            "Type a keyword (e.g. 'hydro reservoir Switzerland 2030') and pick a "
            "result to download."
        )
        quick = st.text_input(
            "Search",
            key="ds_quick_search",
            placeholder="solar irradiation CH",
        )
        if quick.strip():
            with st.spinner("Searching the catalog…"):
                hits = sparql(_make_search_query(quick.strip()))
            if hits:
                hit_df = _safe_dataframe(
                    hits,
                    {
                        "dataset_id": "Dataset ID",
                        "title": "Title",
                        "format": "Format",
                        "branch": "Branch",
                        "owner": "Owner",
                        "issued": "Uploaded",
                    },
                )
                pick = st.dataframe(
                    hit_df,
                    use_container_width=True,
                    hide_index=True,
                    on_select="rerun",
                    selection_mode="single-row",
                    key="ds_quick_table",
                )
                picked_rows = (
                    pick.selection.get("rows", []) if hasattr(pick, "selection") else []
                )
                st.caption(f"{len(hits)} match(es) - click a row to download it.")
                if picked_rows:
                    row = hits[picked_rows[0]]
                    did = row.get("dataset_id", "")
                    fname = f"{did}.{row.get('format', 'dat')}"
                    payload = _download_dataset(did, active_repo)
                    if payload is not None:
                        st.download_button(
                            f"⬇ Download {fname} ({len(payload):,} bytes)",
                            data=payload,
                            file_name=fname,
                            mime="application/octet-stream",
                            key="ds_quick_dl",
                        )
            else:
                st.info(
                    f"Nothing in '{active_repo}' matches those terms. Try fewer "
                    "words, or switch repository in the sidebar."
                )

    st.markdown('<hr class="soft-hr">', unsafe_allow_html=True)

    if ds_rows:
        df = pd.DataFrame(ds_rows)
        df["owner"] = df["owner"].astype(str).str.replace(r".*agent_", "", regex=True)
        df["dataset_id"] = df["dataset"].astype(str).str.replace(r".*#", "", regex=True)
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
        ds_df = _safe_dataframe(
            df.to_dict("records"), col_map, numeric=("size_kb",)
        )
        st.dataframe(ds_df, use_container_width=True, hide_index=True)
        st.caption(f"{len(ds_df)} dataset(s) shown")
        st.download_button(
            "⬇ Download this table as CSV",
            data=_csv_bytes(ds_df),
            file_name=f"{active_repo}_datasets.csv",
            mime="text/csv",
            key="ds_table_csv",
        )
    else:
        _no_data_hint(
            "Datasets appear here once something is uploaded to this repository."
        )


# ── Tab 2 - Entity class breakdown ──────────────────────────────────────────

with tab_cls:
    st.subheader("CESDM Entity Classes")
    st.caption(
        "How many datasets in this repository mention each CESDM entity class. "
        "An entity class is a modelling concept from the Common Energy Systems "
        "Data Model - ElectricalBus, ConversionUnit, Profile and so on."
    )

    # One query for both the chart and the examples table: counting in pandas
    # avoids a second round trip and keeps the two views consistent.
    cls_pairs = sparql("""\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>
SELECT ?cls ?dataset ?title WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:containsEntityClass ?cls ;
             dcat:title ?title .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
}""")

    if cls_pairs:
        pairs = pd.DataFrame(cls_pairs)
        for col in ("cls", "dataset", "title"):
            pairs[col] = pairs[col].fillna("").astype(str)

        grouped = (
            pairs.groupby("cls")
            .agg(
                datasetCount=("dataset", "nunique"),
                examples=("title", lambda t: ", ".join(list(dict.fromkeys(t))[:3])),
            )
            .reset_index()
            .sort_values("datasetCount", ascending=False)
        )

        fig = px.bar(
            grouped,
            x="cls",
            y="datasetCount",
            labels={"cls": "Entity Class", "datasetCount": "Datasets"},
        )
        _theme_fig(fig)
        fig.update_traces(marker_color=P["accent"], marker_line_width=0)
        fig.update_layout(xaxis_tickangle=-35)
        st.plotly_chart(fig, use_container_width=True)

        st.markdown("**Classes and example datasets** - click a row to list its datasets")
        cls_df = _safe_dataframe(
            grouped.to_dict("records"),
            {
                "cls": "Entity Class",
                "datasetCount": "Datasets",
                "examples": "Example datasets (up to 3)",
            },
            numeric=("datasetCount",),
        )
        cls_sel = st.dataframe(
            cls_df,
            use_container_width=True,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="cls_table",
        )
        chosen = (
            cls_sel.selection.get("rows", []) if hasattr(cls_sel, "selection") else []
        )
        if chosen:
            cls_name = grouped.iloc[chosen[0]]["cls"]
            st.markdown(f"**Datasets containing `{cls_name}`**")
            members = _catalog_get(
                "/catalog/datasets", params={"entity_class": cls_name, "limit": 200}
            )
            if members:
                st.dataframe(
                    _safe_dataframe(
                        members,
                        {
                            "dataset_id": "Dataset ID",
                            "title": "Title",
                            "format": "Format",
                            "branch": "Branch",
                            "owner": "Owner",
                            "uploaded": "Uploaded",
                        },
                    ),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.info(f"No datasets returned for '{cls_name}'.")

        st.download_button(
            "⬇ Download class breakdown as CSV",
            data=_csv_bytes(cls_df),
            file_name="entity_classes.csv",
            mime="text/csv",
            key="cls_csv",
        )
    else:
        _no_data_hint(
            "Entity classes appear after a CESDM model is uploaded and shredded "
            "(Tier 2 or Tier 3); raw CSV uploads carry none."
        )


# ── Tab 3 - Scenario grouping ───────────────────────────────────────────────

with tab_scen:
    st.subheader("Datasets by Scenario")
    st.info(
        "A **scenario** groups datasets that share a common model configuration "
        "(target year, geography, model version). Datasets in the same scenario "
        "are typically variations of the same base system."
    )

    # The gateway already groups scenarios and counts their members, so this
    # uses /catalog/scenarios rather than re-implementing the group-by in
    # hand-written SPARQL.
    scenarios = _catalog_get("/catalog/scenarios")

    if scenarios:
        overview = _safe_dataframe(
            scenarios,
            {
                "scenario_id": "Scenario ID",
                "name": "Name",
                "target_year": "Target year",
                "region": "Region",
                "temporal_resolution": "Resolution",
                "dataset_count": "Datasets",
            },
            numeric=("dataset_count",),
        )
        st.download_button(
            "⬇ Download scenario overview as CSV",
            data=_csv_bytes(overview),
            file_name="scenarios.csv",
            mime="text/csv",
            key="scen_csv",
        )

        for scen in scenarios:
            sid = scen.get("scenario_id", "")
            name = scen.get("name") or sid
            count = scen.get("dataset_count") or 0
            facts = [
                f"{count} dataset{'s' if count != 1 else ''}",
                f"target year {scen['target_year']}" if scen.get("target_year") else "",
                f"region {scen['region']}" if scen.get("region") else "",
                scen.get("temporal_resolution") or "",
            ]
            subtitle = " · ".join(f for f in facts if f)

            with st.expander(f"**{name}** - {subtitle}", expanded=False):
                st.caption(f"IRI: `energy:{sid}`")
                members = _catalog_get(
                    "/catalog/datasets", params={"scenario": sid, "limit": 200}
                )
                if members:
                    st.dataframe(
                        _safe_dataframe(
                            members,
                            {
                                "dataset_id": "Dataset ID",
                                "title": "Title",
                                "format": "Format",
                                "branch": "Branch",
                                "owner": "Owner",
                                "uploaded": "Uploaded",
                                "file_size_kb": "Size (KB)",
                            },
                            numeric=("file_size_kb",),
                        ),
                        use_container_width=True,
                        hide_index=True,
                    )
                else:
                    st.info(
                        f"The catalog counts {count} dataset(s) in this scenario but "
                        "returned none for the facet query - they may have been "
                        "superseded since the count was computed."
                    )
    else:
        _no_data_hint(
            "Scenario groupings appear when datasets carry "
            "<code>energy:belongsToScenario</code>, which the gateway writes for "
            "Tier 3 scenario uploads and for companion files on the same branch."
        )


# ── Tab 4 - SPARQL console ──────────────────────────────────────────────────

# Every preset is scoped by the gateway's inject_repo_filter(), which splices
# `?dataset energy:inRepository "..."` into the GRAPH block. Do not add that
# clause by hand - it double-scopes and silently returns nothing. The subject
# must stay named ?dataset for the injector to find it.
_PRESETS: dict[str, str] = {
    "List datasets": """\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?title ?branch WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             energy:lakefsBranch ?branch .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} LIMIT 20""",
    "Find datasets uploaded by someone": """\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>

# Change the owner substring below, or remove the FILTER line to list everyone.
# Note: the gateway's write-guard scans the whole query text, comments included,
# so avoid SPARQL update keywords in prose here or the query is refused with 400.
SELECT ?owner ?title ?issued WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             dcat:issued ?issued ;
             prov:wasAttributedTo ?owner .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
    # Put a name between the quotes to narrow this down; "" matches every owner.
    FILTER(CONTAINS(LCASE(STR(?owner)), ""))
  }
} ORDER BY DESC(?issued) LIMIT 50""",
    "List entity classes": """\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?cls (COUNT(DISTINCT ?dataset) AS ?datasets) WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             energy:containsEntityClass ?cls .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} GROUP BY ?cls ORDER BY DESC(?datasets)""",
    "Count triples per dataset": """\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset (COUNT(*) AS ?triples) WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             ?p ?o .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} GROUP BY ?dataset ORDER BY DESC(?triples)""",
    "List branches": """\
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?branch (COUNT(DISTINCT ?dataset) AS ?datasets) WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             energy:lakefsBranch ?branch .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} GROUP BY ?branch ORDER BY DESC(?datasets)""",
}

_DEFAULT_Q = _PRESETS["List datasets"]

with tab_sparql:
    st.subheader("SPARQL Query Console")
    st.caption(
        "Run queries directly against the catalog graph. Results are scoped to the "
        "active repository automatically - do not add an inRepository filter yourself."
    )
    _casual_hint()

    preset_name = st.selectbox(
        "Preset query",
        list(_PRESETS),
        key="cq_preset",
        help="Pick a starting point, then edit it freely in the editor below.",
    )
    if st.button("Load preset into editor", use_container_width=False):
        st.session_state["cq"] = _PRESETS[preset_name]
        st.rerun()

    cq = st.text_area(
        "Query",
        value=st.session_state.get("cq", _DEFAULT_Q),
        height=300,
        label_visibility="collapsed",
        key="cq_editor",
    )

    if st.button("Run Query", type="primary"):
        # Goes through sparql(), so it carries X-CESDH-Repository and is wrapped
        # in _warm_retry - a raw requests.post here would 503 on Ollama cold start.
        with st.spinner("Querying…"):
            rows = sparql(cq, timeout=30)
        st.session_state["cq_rows"] = rows
        st.session_state["cq_ran"] = True

    if st.session_state.get("cq_ran"):
        rows = st.session_state.get("cq_rows", [])
        if rows:
            qdf = _safe_dataframe(rows)
            st.dataframe(qdf, use_container_width=True, hide_index=True)
            st.caption(f"{len(rows)} row(s) returned")
            st.download_button(
                "⬇ Download results as CSV",
                data=_csv_bytes(qdf),
                file_name="sparql_results.csv",
                mime="text/csv",
                key="cq_csv",
            )
        else:
            repo = st.session_state.get("repository", DEFAULT_REPOSITORY)
            counts, _ = _repository_dataset_counts()
            if counts.get(repo, 0) == 0:
                st.info(
                    f"0 rows - repository '{repo}' has no datasets yet. Switch to a "
                    "populated repository in the sidebar, or upload something first."
                )
            else:
                st.info(
                    "0 rows. Common causes: a `FILTER` clause that excludes "
                    "everything, a predicate that does not exist in this catalog "
                    "(check the RDF vocabulary reference), or a subject variable "
                    "not named `?dataset` - the repository scope is injected onto "
                    "that exact name."
                )
