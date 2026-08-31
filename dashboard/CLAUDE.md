# dashboard - Streamlit Dashboard Context

This file covers the Streamlit dashboard sub-system. For platform-wide context see the root `CLAUDE.md`.

## Key File

| File | Purpose |
|------|---------|
| `app.py` | Streamlit entrypoint - all views and the embedded SPARQL console |
| `Dockerfile` | Container build for the dashboard service |
| `requirements.txt` | Dashboard-specific Python dependencies |

## Service

The dashboard runs at **http://localhost:8501** (inside the Docker Compose stack).

It communicates with the rest of the platform exclusively through the **FastAPI gateway** at `:8080` - it does not call LakeFS or Fuseki directly.

**Repository is mandatory on every gateway call.** The sidebar's "Project" section holds a `repository` text input (`st.session_state["repository"]`, default `DEFAULT_REPOSITORY` = env var `GATEWAY_REPOSITORY` or `"energy-repository"`). `_repo_headers()` reads it and every `_catalog_get()`/`sparql()` call - plus the Query Console's direct `requests.post`, and the generated SDK snippets - send it as `X-CESDH-Repository`. Without this header every gateway endpoint the dashboard calls returns `422`. Switching the sidebar value re-scopes every tab to a different project on the next rerun.

**Cross-repository discovery.** `_list_repositories()` calls `GET /repositories` (deliberately unscoped, no repository header) to populate the Catalog tab's repository dropdown: `["All Repositories"] + _list_repositories()`. Picking a single named repository passes it as `repository_override` to `_catalog_get()`, which sends that value as `X-CESDH-Repository` instead of the sidebar's global selection - this lets the Catalog tab browse a different project than the rest of the dashboard without changing the sidebar. Picking `"All Repositories"` calls `GET /catalog/datasets/all` instead, which needs no `X-CESDH-Repository` header at all and returns a `repository` column on every row so results from different projects can be told apart in the results table.

**Liveness probe must never hit an LLM-backed endpoint.** `_gateway_up()` polls `GET /health`, not `/search` - Streamlit reruns the whole script on every widget interaction, so this probe fires often, and `/search` invokes Ollama on every call. Combined with the probe's short client-side timeout, that previously left abandoned inference calls piling up server-side. Keep the liveness probe on a cheap, non-LLM endpoint if you add new ones.

**Cold-start retry.** `_warm_retry()` wraps `_catalog_get()`/`sparql()` gateway calls: on a `503` (backend cold start - e.g. Ollama still loading its model, or Fuseki briefly overloaded during that load) it retries once after a 3s backoff with a `st.warning`, then gives up. Preserve this wrapper when adding new gateway call sites that can 503 during stack warmup.

## Views

The dashboard has five tabs. The first tab is the primary discovery entry point for data scientists.

| Tab | What it shows | API calls |
|---|---|---|
| **Catalog** | Faceted dataset browser with filter panel and SDK snippet generator | `GET /catalog/branches`, `GET /catalog/entity-classes`, `GET /catalog/datasets` |
| **Datasets** | Full dataset inventory with text search | `POST /search/sparql` (direct SPARQL) |
| **Entity Classes** | Bar chart of CESDM class distribution across all active datasets | `POST /search/sparql` |
| **Scenarios** | Datasets grouped by `belongsToScenario` | `POST /search/sparql` |
| **Query Console** | Free-form SPARQL editor with preset queries | `POST /search/sparql` |

### Catalog tab - filter → endpoint mapping

| Sidebar filter | SPARQL predicate | Catalog endpoint param |
|---|---|---|
| Branch | `energy:lakefsBranch` | `?branch=` |
| Format | `dcat:format` | `?format=` |
| Entity class | `energy:containsEntityClass` | `?entity_class=` |

The Catalog tab never calls `POST /search/sparql` directly - it uses the structured `/catalog/*` endpoints. The other four tabs continue to use `POST /search/sparql` unchanged.

### SDK snippet pattern

When a row is selected in the Catalog tab, the dashboard renders a format-aware `st.code` block.

For in-memory formats (`yaml`, `json`, `csv`):
```python
import cesdh

# EntityClass1
# EntityClass2
df = cesdh.download_to_dataframe("{dataset_id}", repository="{repository}")
df.head()
```

For large binary formats (`hdf5`, `datapackage`):
```python
import cesdh

path = cesdh.download_to_file("{dataset_id}", destination=".", repository="{repository}")
# file saved to disk - use h5py, pandas, or frictionless to open
```

`{repository}` is the sidebar's current `st.session_state["repository"]` value - the snippet always matches whichever project is selected.

Entity class comments are omitted when none are indexed for the dataset. The snippet is copy-pasteable from the browser's built-in copy button on the code block.

## Coding Rules

**Streamlit:** Use `st.cache_data` (not the deprecated `st.cache`) for any result that is fetched from the gateway and can be reused within a session. Avoid blocking calls inside render loops - use `st.spinner` for slow gateway requests.

**`pyarrow` is pinned, not left to `streamlit`'s loose bound.** `dashboard/requirements.txt` pins `pyarrow==16.1.0` explicitly - `streamlit==1.35.0` only declares `pyarrow>=7.0`, so an unpinned build resolves whatever is newest at build time, and an ABI gap between a ~2024 Streamlit and a much newer pyarrow is a credible cause of `st.dataframe` segfaults (exit 139, no Python traceback). Before handing a DataFrame to `st.dataframe`, coerce mixed-type object columns explicitly (numeric columns via `pd.to_numeric(..., errors="coerce")`, everything else that mixes `None`/values via `.astype(str)`) rather than letting pyarrow infer a type at serialization time - see the Catalog tab's `cat_df` construction in `app.py` for the pattern.

**No direct backend access:** The dashboard must not import from `src/gateway` or `src/sdk` directly. All data access goes through HTTP calls to the gateway.
