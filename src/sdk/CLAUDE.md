# src/sdk - Python SDK Context

This file covers the `cesdh` functional package and its underlying `EnergyDLMClient`. For platform-wide context see the root `CLAUDE.md`.

## Key Files

| File | Purpose |
|------|---------|
| `__init__.py` | `cesdh` public API - top-level functions backed by a module-level singleton; the official user-facing interface |
| `client.py` | `EnergyDLMClient` - internal class that routes all operations through the gateway; no LakeFS credentials needed by callers |

## Official Interface - `cesdh` Functional Package

The official user-facing interface is the functional `cesdh` package namespace. The platform is multi-repository native: every function that reaches the gateway takes a required `repository` argument naming the target project (e.g. `"project-alpha"`). There is no default repository and no legacy single-repo mode - omitting `repository` raises `TypeError` (module functions) or `ValueError` (blank string). Package functions are otherwise stateless to prevent notebook state contamination; a small internal cache (`_client_for`) keeps one `EnergyDLMClient` per repository string so repeated calls against the same project don't reconnect.

```python
import cesdh

df = cesdh.download_to_dataframe("dataset_abc123", repository="project-alpha")
results = cesdh.search("2030 offshore wind scenarios", repository="project-alpha", limit=10)
cesdh.upload_raw("my_model.yaml", owner="alice", repository="project-alpha", branch="scenario_CH_2040")
```

The gateway endpoint (not the repository) is resolved once at import time:
```python
DEFAULT_ENDPOINT = os.getenv("CESDH_DATA_HUB_ENDPOINT", "http://localhost:8080")
```
To target a non-default gateway, set `CESDH_DATA_HUB_ENDPOINT` before importing `cesdh`.

### Function → method mapping

Every `cesdh` function below takes a required `repository: str` argument (omitted from this table for brevity) that is forwarded as the `X-CESDH-Repository` header on every gateway call, via `_client_for(repository)`.

| `cesdh` function | Underlying `EnergyDLMClient` method |
|---|---|
| `download_to_dataframe(dataset_id, *, branch, file_type)` | `download_to_dataframe` |
| `upload_raw(file_path, owner, branch, ...)` | `upload_model` |
| `search(query, limit, timeout)` | `search` |
| `sparql(query)` | `sparql` |
| `delete_dataset(dataset_id)` | `delete_dataset` |
| `delete_scenario(scenario_id, force, cascade)` | `delete_scenario` |
| `download_to_file(dataset_id, destination)` | `download_to_file` |
| `list_branches()` | `list_branches` |
| `list_scenarios(branch)` | `list_scenarios` |
| `list_datasets(branch, format, entity_class, scenario, limit)` | `list_datasets` |
| `list_entity_classes()` | `list_entity_classes` |
| `get_entity(dataset_id, entity_id)` | `get_entity` |
| `list_entities(dataset_id, class_name)` | `list_entities` |
| `get_schema(dataset_id)` | `get_schema` |
| `scenario_summary()` | `scenario_summary` |
| `get_system_nodes(dataset_id)` | `get_system_nodes` |
| `get_entity_attributes(dataset_id, entity_class)` | `get_entity_attributes` |
| `get_scenario_lineage(scenario_id)` | `get_scenario_lineage` |
| `get_branch_changes(branch, base)` | `get_branch_changes` |
| `get_file_branches_history(file_path, include_superseded)` | `get_file_branches_history` |
| `relate_data_to_scenarios(dataset_id, scenario_ids)` | `relate_data_to_scenarios` |
| `unlink_data_from_scenario(dataset_id, scenario_id)` | `unlink_data_from_scenario` |
| `create_repository()` | `create_repository` |
| `delete_repository(confirm)` | `delete_repository` |
| `create_branch(branch, source)` | `create_branch` |
| `create_tag(tag, ref)` | `create_tag` |
| `list_tags()` | `list_tags` |

`CESDHClient` (alias for `EnergyDLMClient`) is importable from `cesdh` as an advanced escape hatch for complex multi-target scripts that need explicit endpoint control, but it is hidden from default autocomplete.

`CesDHQueryError` (subclass of `RuntimeError`) is raised by the three high-level query helpers when the gateway or SPARQL layer returns an error. Callers may catch it to handle failures gracefully without exposing raw HTTP tracebacks.

## Semantic Abstraction Rule

> The client SDK must expose Pythonic abstraction wrappers for common metadata search operations (such as listing scenarios, fetching node inventories, and tracking data lineage). These methods must internalize raw SPARQL syntax, manage graph federation transparently, and consistently return tabular Pandas DataFrames to minimise cognitive friction for researchers.

> The SDK must expose `get_branch_changes(branch, base="main") -> pd.DataFrame` to surface all active (non-superseded) datasets uploaded to a branch as a structured DataFrame (columns: path, type, size_bytes, last_modified). The implementation queries the Fuseki semantic catalog (energy:lakefsBranch predicate) rather than the LakeFS diff endpoint, because the catalog is the authoritative source for branch membership on this platform. The `type` field is always "added" for active datasets. The `base` parameter is accepted for API compatibility. Raises CesDHQueryError on catalog failures.

> **The SDK must support retroactive, post-upload semantic mapping.** Researchers must be able to utilize `relate_data_to_scenarios()` to attach an existing dataset to one or multiple scenario/sub-scenario nodes in the Fuseki catalog graph at any point after the physical asset has been ingested via `upload_raw()`. The function is strictly additive - it appends `energy:belongsToScenario` triples without overwriting any historical scenario bindings already present on the dataset node. The SPARQL UPDATE is idempotent. The gateway helper that constructs the UPDATE string is `build_scenario_bind_sparql()` in `src/gateway/services/rdf_builder.py`, which is independently unit-tested.

> **The system must support a scoped correction tool for relationship mutations.** The SDK must expose `unlink_data_from_scenario(dataset_id, scenario_id)` mapping to `DELETE /datasets/{dataset_id}/scenarios/{scenario_id}` on the gateway. This operation must strictly execute a targeted SPARQL `DELETE DATA` on a single `energy:belongsToScenario` triple. Bulk relationship wipes are prohibited to maintain data lineage integrity, and physical LakeFS file stores must remain untouched. The gateway helper that constructs the DELETE string is `build_scenario_unbind_sparql()` in `src/gateway/services/rdf_builder.py`, which is independently unit-tested.

> **Data-to-scenario mapping must be explicit, order-independent, and non-exclusive.** The SDK accepts an optional `scenario_ids` parameter (string or list of strings) on `upload_raw()`. Each entry writes one `energy:belongsToScenario` triple to the catalog graph, allowing a single physical data asset to support one or multiple scenario/sub-scenario horizons simultaneously. When `scenario_ids` is supplied the gateway bypasses branch-inference companion binding. The SDK also exposes `relate_data_to_scenarios(dataset_id, scenario_ids) -> bool` for retrospective binding of already-uploaded datasets to additional scenarios. The call is idempotent (SPARQL INSERT DATA). Upload order no longer dictates scenario membership.

> The SDK must expose a unified `get_file_branches_history(file_path, include_superseded=False)` audit utility. This function must fuse physical storage trees from LakeFS (branch enumeration, object stat, commit committer) with semantic metadata from Fuseki (`energy:supersededBy` lifecycle constraints), surfacing branch names, content hashes, and ownership data in a single DataFrame while respecting supersession filters by default.

SDK callers never need direct LakeFS credentials; the gateway owns that credential boundary.

## Repository / Branch / Tag Lifecycle Rules

> **Branch and tag names must satisfy LakeFS's ref rule: letters, digits, underscores and dashes only, and they cannot start with a dash.** Slashes are *not* permitted - `scenario/CH_2040` is rejected by LakeFS itself, so use `scenario_CH_2040`. The SDK validates this client-side (`_validate_branch`) before any HTTP call, and the gateway validates again in `lakefs_client.validate_ref_name()`. A malformed name returns `422` from the SDK/ingress form validation or `400` from the versioning routes - never `503`, which is reserved for LakeFS actually being unreachable.

These back `POST /versioning/repository`, `POST /versioning/branches`, `POST /versioning/tags` and `GET /versioning/tags` (`src/gateway/routers/versioning.py`). They are repository-scoped like every other dataset route; `routers/repositories.py` stays the unscoped discovery listing.

> **Repository and branch creation are strict, not idempotent.** `create_repository()` and `create_branch()` raise HTTP `409` when the target already exists. This is deliberate: uploads autoprovision a repository on first write, so a typo'd project name would otherwise silently bring a second repository into being. The strict calls are the opt-in pre-flight that makes the typo loud. The idempotent internals (`ensure_repository`, `ensure_branch`) are unchanged and still back autoprovisioning.

> **Tags are immutable.** `create_tag(tag, ref)` raises HTTP `409` on an existing name and never repoints it - a tag cited in a paper must keep resolving to the same bytes. There is no force/overwrite flag; pick a new name (the timestamped `run-<UTC>` convention makes collisions rare) or delete the tag out-of-band if you genuinely must.

> **Repository teardown is explicit and confirmed.** `delete_repository(repository, confirm=repository)` removes a project from all three stores - Fuseki catalog rows and per-dataset graphs, the LakeFS repository, and the dedicated MinIO bucket - and returns a per-store report so a partial teardown is visible. It exists because doing this by hand desynchronises the platform: catalog rows survive and `delete_dataset` can no longer remove them (it needs the object to exist), and the leftover bucket makes LakeFS refuse to recreate the project name (`storage namespace already in use`). Relatedly, `delete_dataset` now purges the catalog entry even when storage removal fails, returning `lakefs_commit_id: null` - a dataset must always be able to be made consistent with reality.

> **Domain metadata is an open vocabulary.** `upload_raw(..., dcat_metadata={...})` writes standards-aligned catalog triples. Keys take three forms: a curated shorthand (`carrier`, `unit`, `temporal_resolution`, `license`, `spatial_coverage`, `publisher`, `source`, `theme`, `accrual_periodicity`, `measurement_type`, plus `temporal_start`/`temporal_end` and `keywords`), a CURIE in a declared prefix (`dcterms:conformsTo`, `qudt:hasQuantityKind`, `energy:biddingZone`), or a full IRI in angle brackets for any other vocabulary. Values may be scalars, lists (one triple each), `{"value": …, "datatype": "xsd:…"}` for typed literals, or `{"iri": …}` to force an IRI. **Unknown or malformed keys raise `MetadataValidationError` → HTTP 422 with the upload rolled back** - metadata is never silently discarded. Predicate text is validated, not escaped, because it reaches a SPARQL predicate position.

> **Commit messages are per-upload.** `upload_raw(..., commit_message="...")` replaces the auto-generated `ingest: dataset=… owner=… format=…` subject on that upload's LakeFS commit; the structured commit metadata (`dataset_id`, `owner`, `format`, `ingested_at`) is attached either way. There is no separate commit endpoint: the gateway commits after every upload, so nothing is ever left staged and a standalone "commit the run" call would only ever produce an empty commit. Use a tag to mark a whole run.

## Ingestion Architecture Constraints

**Heterogeneous archive processing:** Archives (ZIPs) containing mixed formats (e.g., HDF5 and YAML) must never be routed blindly to a single parser. SDK callers can upload heterogeneous ZIP bundles to `cesdh.upload_raw()` without pre-sorting; the platform parses all inner file types automatically.

**Three-tier structural fingerprinting:** The ingestion pipeline dynamically classifies files based on implicit structural fingerprinting - no explicit schema tags are required. SDK callers never need to pre-classify or annotate uploads.

- **Tier 3 (Scenario Blueprint):** Strictly YAML; detected by scenario envelope keys (`scenario_content`, `scenario_metadata`) or delta markers (`added_components`, `modified_components`, `deleted_components`). Triggers full CESDM validation and sub-scenario delta inflation.
- **Tier 2 (CESDM-Aligned Data):** JSON, YAML, or CSV; detected by CESDM entity class names or network topology vocabulary as top-level keys, or by CSV filenames matching entity class conventions. Full CESDM structural validation; always treated as a complete baseline.
- **Tier 1 (Generic Asset):** Fallback for files with no Tier 2 or Tier 3 structural fingerprint, or for partial matches below the 60% confidence threshold. Bypasses all CESDM schema validation and ingests without blocking errors. Suitable for simulation configs, lookup tables, or supplementary documentation.

**`force_tier` override:** Because routing relies on implicit fingerprinting, the gateway and SDK support a `force_tier` manual override to mitigate pattern-matching edge cases. Pass `force_tier` to `cesdh.upload_raw()` with one of three string values: `"generic"` (Tier 1 - bypass validation), `"cesdm"` (Tier 2 - full CESDM structural validation, treated as baseline), `"scenario"` (Tier 3 - full validation + delta inflation). When `force_tier` is supplied, automated fingerprinting is skipped entirely. Partial structural matches that fail to clear the high-confidence threshold must fall back to Tier 1 without throwing blocking execution exceptions.

**Branch-based companion binding:** Upload order matters for branch-based analysis bundles. Upload the Tier 3 Scenario blueprint first on a named branch; the gateway records the scenario ID in the catalog. Any Tier 1 or Tier 2 companion file (profile data, configuration asset, supplementary CESDM data) subsequently uploaded to the same branch is automatically linked via `energy:belongsToScenario` - no extra SDK call is needed. Companion files uploaded before the Tier 3 scenario file will not be retroactively linked.

## Naming Convention Rule

SDK data retrieval methods must retain generic, format-focused naming conventions (e.g., `download_to_dataframe()`) to support multi-tier data ingestion asset layers without falsely implying domain-specific constraints like scenarios. A function that downloads YAML, CSV, HDF5, or JSON assets must not be named after a single domain concept.

## SDK-as-Standard Rule

All external client tools, live demonstration workflows, and user tutorials must interface with the platform via the `cesdh` package defined in `src/sdk/`. Raw gateway API access (direct `requests.post` to `/ingress/upload`, `/search/sparql`, etc.) is restricted to internal core communication pipelines (`src/gateway/`, `src/ingestion/`). This rule applies to:

- All scripts under `scripts/`
- All tutorial and how-to code snippets under `docs/`
- Any downstream analysis tools or notebooks that consume platform data

The single exception is pre-flight infrastructure operations not yet exposed by the SDK (e.g., LakeFS branch creation), which must be clearly labelled as infrastructure setup and kept minimal.

## Data Governance Rules

> **DIRECT ROOT PUSHES TO MAIN ARE FORBIDDEN.** All object data storage actions must route through the SDK path hierarchy (`[repo]/[branch]/[raw|transformed|analytics]/`) and execute via localized feature branches.

`upload_model()` defaults to `allow_direct_main=False`. When `branch="main"` (the default), the gateway auto-creates an ephemeral `ingest-{dataset_id}` feature branch, writes data to the `raw/` tier, merges to main after validation, and cleans up the branch. Set `allow_direct_main=True` only for pre-approved infrastructure or migration operations.

## Coding Rules

**Python version:** Target Python 3.9+. Use `Optional[T]` from `typing` (not `T | None`) to stay compatible with 3.9. Use `from __future__ import annotations` at the top of any module that needs forward references in type hints.

**Type hints:** Enforce strict type hints throughout (`dict[str, Any]`, `list[Entity]`, `Optional[...]`). No untyped public functions or methods.

**Pandas:** Use vectorized operations; avoid iterating over rows (`.iterrows()`). Handle large `.h5` files using chunking or `HDFStore` to prevent memory bloat.

**Testing:** Unit tests (`tests/unit/`) run without a Docker stack and cover pure functions. Integration tests (`tests/integration/`) drive the real gateway stack via a session-scoped Docker Compose fixture in `tests/integration/conftest.py` - do not mock the gateway HTTP layer at the integration level. Run with:
```bash
pytest tests/unit/ -v                        # no stack needed
pytest tests/integration/ -m integration -v  # requires docker compose up
```
`pytest.ini` at the repo root declares `testpaths = tests` and registers the `integration` marker.

## Multi-Repository SDK Rules

**Repository context is mandatory - the primary and only project isolation mechanism.** There is no platform-wide default repository and no legacy single-repo mode. Every gateway call carries the `X-CESDH-Repository` HTTP header.

**`EnergyDLMClient` constructor:** `repository: str` is a required constructor argument (no default, no environment-variable fallback) - one client instance targets exactly one project repository for its whole lifetime. Passing a blank/whitespace repository raises `ValueError`; omitting it raises `TypeError`.

**`_repo_headers()`:** Internal helper, no arguments - always returns `{"X-CESDH-Repository": self.repository}`. There is no per-call override; if a script needs to talk to two projects, it constructs two clients (or, via the `cesdh` functional API, calls two functions with different `repository=` arguments - `_client_for()` caches one client per repository string).

**`cesdh` functional API:** every top-level function takes `repository: str` as a required argument, resolved to a cached `EnergyDLMClient` via `_client_for(repository)`. This is a required argument, not a keyword default, so callers cannot silently forget it.
