# Python SDK reference

The `cesdh` package - **Common Energy Systems Data Hub**, named to match **CESDM**, the Common
Energy Systems Data Model - is the supported way to use the platform from Python. It wraps every gateway
endpoint, resolves storage locations for you, and returns Pandas DataFrames where a DataFrame is
the natural answer.

**Install** (from the repository root):

```bash
python -m pip install -e ./src/sdk
```

**Gateway URL** comes from `CESDH_DATA_HUB_ENDPOINT` (default `http://localhost:8080`), resolved
once at import time. It is orthogonal to `repository` - one gateway serves any number of projects.

For the HTTP endpoints these methods call, see the [Gateway HTTP API](api.md).

## Two ways to call it

The package offers the same capabilities through two surfaces. They are interchangeable; pick by
how many projects a script touches.

**Functional API** - `repository` on every call. This is the documented default.

```python
import cesdh

cesdh.upload_raw("model.yaml", owner="alice", repository="project-alpha", branch="scenario_CH_2040")
df = cesdh.download_to_dataframe("dataset_abc123", "project-alpha")
cesdh.search("2030 offshore wind scenarios", repository="project-alpha", limit=10)
```

`repository` is **required** on every function that reaches the gateway. Omitting it raises
`TypeError`; a blank or whitespace string raises `ValueError`. Internally `_client_for(repository)`
caches one client per repository string, so there is no module-level singleton to configure.

**Client API** - one instance bound to one project for its lifetime. Useful for long-running
scripts, or when you need a non-default gateway URL.

```python
from cesdh import CESDHClient

client = CESDHClient(repository="project-alpha", gateway_url="http://localhost:8080")
client.upload_model("model.yaml", owner="alice")
```

`CESDHClient` is an alias for `EnergyDLMClient`. Method names differ slightly between the two
surfaces - `cesdh.upload_raw()` is the functional form of `client.upload_model()` - and each entry
below gives both.

---

## Function index

| Function | Purpose |
|---|---|
| [`upload_raw`](#upload_raw-upload_model) | Ingest a file: validate, version, catalog |
| [`download_to_dataframe`](#download_to_dataframe) | Fetch a dataset into a Pandas DataFrame |
| [`download_to_file`](#download_to_file) | Stream a dataset to disk in 8 MB chunks |
| [`search`](#search) | Natural-language catalog search |
| [`sparql`](#sparql) | Direct read-only SPARQL |
| [`list_branches`, `list_scenarios`, `list_datasets`, `list_entity_classes`](#list_branches-list_scenarios-list_datasets-list_entity_classes) | Faceted catalog browsing |
| [`scenario_summary`](#scenario_summary) | All scenarios as a DataFrame |
| [`get_system_nodes`](#get_system_nodes) | All entities in a dataset's inflated system graph |
| [`get_entity_attributes`](#get_entity_attributes) | Attribute values in long format |
| [`get_scenario_lineage`](#get_scenario_lineage) | A baseline and everything derived from it |
| [`get_branch_changes`](#get_branch_changes) | Active datasets on a branch |
| [`get_file_branches_history`](#get_file_branches_history) | One path's snapshots across all branches |
| [`relate_data_to_scenarios`](#relate_data_to_scenarios) | Bind a dataset to scenarios after upload |
| [`unlink_data_from_scenario`](#unlink_data_from_scenario) | Remove one scenario binding |
| [`create_repository`, `delete_repository`](#create_repository-delete_repository) | Project lifecycle |
| [`create_branch`](#create_branch) | Create a branch explicitly |
| [`create_tag`, `list_tags`](#create_tag-list_tags) | Immutable citable references |
| [`delete_dataset`](#delete_dataset) | Remove a dataset from storage and catalog |
| [`delete_scenario`](#delete_scenario) | Remove a scenario graph, optionally cascading |
| [`get_entity`, `list_entities`, `get_schema`](#get_entity) | In-session model introspection |
| [`CesDHQueryError`](#exceptions) | Raised by the DataFrame helpers |

---

## The client class - `CESDHClient` / `EnergyDLMClient`

**Module:** `src.sdk.client`. `CESDHClient` is an alias; both names refer to the same class.

This is the implementation the functional API caches per repository. Instantiate it directly when
you need a non-default gateway URL, or want one long-lived client per project.

### Constructor

```python
EnergyDLMClient(
    repository: str,                        # required, no default - first positional argument
    gateway_url: str = "http://localhost:8080",
    lakefs_url: str = "http://localhost:8000",
    lakefs_access_key: str | None = None,   # only needed for direct LakeFS S3 operations
    lakefs_secret_key: str | None = None,   # only needed for direct LakeFS S3 operations
)
```

`repository` is mandatory: omitting it raises `TypeError`, passing a blank/whitespace string raises `ValueError`. There is no `lakefs_repo` parameter and no environment-variable fallback - one client instance is permanently bound to exactly one project for its whole lifetime. `self.repository` is used both for the `X-CESDH-Repository` header on every gateway call and for any direct LakeFS URL construction the client does internally (e.g. `get_file_branches_history`'s stat calls).

Downloads go through the gateway (`GET /datasets/{dataset_id}/download`), so LakeFS credentials are **not required** for normal SDK usage. The `lakefs_access_key` / `lakefs_secret_key` fields are retained for scripts that use direct boto3 S3 calls against LakeFS (see [How to Manage Large Files](../how-to/work-with-large-files.md)).

`_repo_headers()` takes no arguments and always returns `{"X-CESDH-Repository": self.repository}`. There is no per-call `repository=` override on any `EnergyDLMClient` method - to work with two projects, construct two clients (the `cesdh` functional API's `_client_for()` cache does this automatically per repository string).

### Methods

#### `upload_raw` / `upload_model`

```python
def upload_model(
    self,
    file_path: str,
    owner: str,
    version: str = "1.0",
    branch: str = "main",
    description: str = "",
    scenario_metadata: dict | None = None,
    force: bool = False,
    allow_direct_main: bool = False,
    derived_from: list | None = None,
    run_id: str | None = None,
    force_tier: str | None = None,
    scenario_ids: str | list[str] | None = None,
    commit_message: str | None = None,
    dcat_metadata: dict | None = None,
) -> dict
```

**`cesdh` wrapper:** `cesdh.upload_raw(file_path, owner, repository, branch="main", version="1.0", ...)`
- `repository` is the third positional argument. It validates client-side before any HTTP call:
`owner` must not contain spaces (it becomes a PROV agent IRI), `run_id` must not contain spaces,
and `branch` must be a name LakeFS accepts (letters, digits, `_`, `-`; no slashes, no leading dash).

Pass `commit_message` to replace the auto-generated LakeFS commit subject. Pass `dcat_metadata` to
attach typed, standards-aligned discovery metadata - see
[RDF Vocabulary](rdf-vocabulary.md#dcat-discovery-metadata).

Opens `file_path`, sends it to `POST /ingress/upload`. Returns the full `UploadResponse` dict.

Raises `HTTPError 409` if an active dataset with the same filename already exists on `branch` and `force=False`. Pass `force=True` to supersede it; the response will include `superseded_dataset_ids` listing what was marked inactive. Superseded datasets are never deleted - they remain downloadable by their `dataset_id`.

When `branch="main"` (the default), the gateway auto-creates a transient `ingest-{dataset_id}` feature branch, writes the file there, merges to `main`, and deletes the branch - the returned `lakefs_uri` always points to `main`. Set `allow_direct_main=True` only for pre-approved infrastructure or migration operations that need to skip this workflow.

Pass `scenario_ids` as a single scenario ID string or a list of strings to pin the dataset to one or more scenarios at upload time. Each entry writes one `energy:belongsToScenario` triple. When `scenario_ids` is supplied, branch-inference companion binding is bypassed: the dataset is linked exactly as specified regardless of what is already on the branch, and upload order no longer matters. Omit `scenario_ids` to use branch inference instead - the default: a Tier 3 blueprint claims the branch it lands on, and any Tier 1/2 file uploaded to that branch afterwards is bound to the same scenario automatically.

Pass `derived_from` as a list of source `dataset_id` strings to declare that this dataset was produced from existing ones. The gateway writes `prov:wasDerivedFrom`, `prov:wasGeneratedBy`, and `prov:used` triples to the Fuseki catalog graph. Pass `run_id` to group multiple output datasets under a single `prov:Activity` node (useful when one simulation run produces several output files). The response field `lineage_activity_id` contains the activity IRI suffix on success, or `null` if no lineage was declared or if the lineage write failed (the upload itself always succeeds).

#### `download_to_dataframe`

```python
def download_to_dataframe(
    self,
    dataset_id: str,
    file_type: str = "auto",
) -> pd.DataFrame
```

1. Calls `GET /datasets/{dataset_id}/resolve` → gets `format`.
2. Calls `GET /datasets/{dataset_id}/download` on the gateway → gateway proxies the file from LakeFS using its own credentials.
3. Parses into a `pd.DataFrame`.

`file_type` overrides the auto-detected format. Supported values: `"auto"`, `"json"`, `"yaml"`, `"csv"`, `"hdf5"`.

For `"json"` and `"yaml"`: returns a flat DataFrame with columns `entity_id`, `class`, and one column per attribute.
For `"hdf5"`: requires the `tables` package (`pip install tables`).

**`cesdh` wrapper:** `cesdh.download_to_dataframe(dataset_id, repository, *, branch=None, file_type="auto")` - `repository` is required (keyword-or-positional, second argument); `branch` is keyword-only and currently reserved for future branch-aware resolution.

#### `download_to_file`

```python
def download_to_file(self, dataset_id: str, destination: str) -> str
```

Streams the dataset from `GET /datasets/{dataset_id}/download` **directly to disk** in 8 MB chunks,
so only one chunk is resident in memory at a time. Returns the resolved `destination` path.

Use this instead of `download_to_dataframe()` for HDF5 or CSV files large enough to exhaust RAM -
`download_to_dataframe()` reads the whole response body before parsing. Read timeout is 300 s.

**`cesdh` wrapper:** `cesdh.download_to_file(dataset_id, destination, repository)` - `repository`
is the third positional argument.

See [Work with large files](../how-to/work-with-large-files.md) for the read-only `h5py` pattern
that pairs with this.

#### `search`

```python
def search(self, query: str, limit: int = 10, timeout: int = 60) -> dict
```

Calls `GET /search?q={query}`. Returns `SearchResponse` dict.

The `results` list contains rows from SPARQL bindings. The `dataset` field in each row is a **full RDF IRI** (e.g. `http://energy.ethz.ch/schema#dataset_a1b2c3d4e5f6`). To pass a result to `download_to_dataframe`, extract the bare ID:

```python
dataset_id = results["results"][0]["dataset"].split("#")[-1]
df = client.download_to_dataframe(dataset_id, file_type="yaml")
```

**`cesdh` wrapper:** `cesdh.search(query, repository, limit=10, timeout=60)` - `repository` is required (second positional argument).

#### `sparql`

```python
def sparql(self, query: str) -> dict
```

Calls `POST /search/sparql` with the given SPARQL query. Returns `SearchResponse` dict. Query must be read-only (SELECT, ASK, CONSTRUCT, DESCRIBE).

**`cesdh` wrapper:** `cesdh.sparql(query, repository)` - `repository` is required (second positional argument).

#### `list_branches`, `list_scenarios`, `list_datasets`, `list_entity_classes`

```python
def list_branches(self) -> list
def list_scenarios(self, branch: str | None = None) -> list
def list_datasets(
    self,
    branch: str | None = None,
    format: str | None = None,
    entity_class: str | None = None,
    scenario: str | None = None,
    limit: int = 100,
) -> list
def list_entity_classes(self) -> list
```

Thin wrappers over [`GET /catalog/branches`](api.md#get-catalogbranches), [`GET /catalog/scenarios`](api.md#get-catalogscenarios),
[`GET /catalog/datasets`](api.md#get-catalogdatasets), and [`GET /catalog/entity-classes`](api.md#get-catalogentity-classes)
respectively - every call is scoped to `self.repository` via `_repo_headers()`. `list_datasets`
raises `ValueError` if `branch` contains spaces (LakeFS rejects branch names with spaces).

There is **no** SDK method for the cross-repository aggregate (`GET /catalog/datasets/all`) or
for repository discovery (`GET /repositories`) - both are gateway/dashboard-only today; every
`cesdh` catalog function is single-repository by design.

**`cesdh` wrappers:** `cesdh.list_branches(repository)`, `cesdh.list_scenarios(repository, branch=None)`,
`cesdh.list_datasets(repository, branch=None, format=None, entity_class=None, scenario=None, limit=100)`,
`cesdh.list_entity_classes(repository)` - `repository` is required (first positional argument) on
every one.

#### `delete_dataset`

```python
def delete_dataset(self, dataset_id: str) -> dict
```

Calls `DELETE /datasets/{dataset_id}`. Returns `DatasetDeleteResponse` dict with `dataset_id` and `lakefs_commit_id`. Raises `HTTPError` on 404 (not found, or dataset belongs to a different repository) or 502/503 (storage error).

**`cesdh` wrapper:** `cesdh.delete_dataset(dataset_id, repository)` - `repository` is required (second positional argument).

#### `delete_scenario`

```python
def delete_scenario(
    self,
    scenario_id: str,
    force: bool = False,
    cascade: bool = False,
) -> dict
```

Calls `DELETE /scenarios/{scenario_id}`. Returns `ScenarioDeleteResponse` dict with `scenario_id`, `datasets_unlinked`, and `datasets_deleted`. Raises `HTTPError` on 409 (referenced by other scenarios - pass `force=True` to override) or 503 (storage error). Pass `cascade=True` to also delete all associated dataset files from LakeFS.

**`cesdh` wrapper:** `cesdh.delete_scenario(scenario_id, repository, force=False, cascade=False)` - `repository` is required (second positional argument).

#### `get_entity`

```python
def get_entity(self, dataset_id: str, entity_id: str) -> dict
```

Calls `GET /models/{dataset_id}/entities/{entity_id}`, sending `X-CESDH-Repository` (via `_repo_headers()`). The gateway requires and enforces this header (`repository: str = Depends(valid_repository)` on the route) against a registry keyed by `(repository, dataset_id)` - a `dataset_id` belonging to a different repository returns `404`. Returns `EntityResponse` dict.

**`cesdh` wrapper:** `cesdh.get_entity(dataset_id, entity_id, repository)` - `repository` is required (third positional argument).

#### `list_entities`

```python
def list_entities(self, dataset_id: str, class_name: str | None = None) -> list
```

Calls `GET /models/{dataset_id}/entities` with optional `class_name` filter, sending `X-CESDH-Repository`. Enforced server-side the same way as `get_entity` - cross-repository access to a real `dataset_id` returns `404`. Returns list of `EntityResponse` dicts.

**`cesdh` wrapper:** `cesdh.list_entities(dataset_id, repository, class_name=None)` - `repository` is required (second positional argument).

#### `get_schema`

```python
def get_schema(self, dataset_id: str) -> dict
```

Calls `GET /models/{dataset_id}/schema/classes`, sending `X-CESDH-Repository`. Enforced server-side the same way as `get_entity`. Returns `{"classes": ["ClassName", ...]}`.

**`cesdh` wrapper:** `cesdh.get_schema(dataset_id, repository)` - `repository` is required (second positional argument).

#### `get_file_branches_history`

```python
def get_file_branches_history(
    self,
    file_path: str,
    include_superseded: bool = False,
) -> pd.DataFrame
```

Traces all historical snapshots of `file_path` across every active LakeFS branch. Returns a DataFrame sorted by `last_modified` descending (newest first).

**Columns:**

| Column | Type | Description |
|---|---|---|
| `branch` | str | LakeFS branch name |
| `path` | str | Repository-relative storage path as returned by LakeFS |
| `owner` | str or None | Researcher or team identifier; extracted from LakeFS object metadata (`owner` or `author` key), falling back to the HEAD commit `committer` field |
| `checksum` | str | Content hash (MD5/ETag) for duplication and variance audits |
| `size_bytes` | int | Physical file size in bytes |
| `last_modified` | str | ISO-8601 UTC timestamp of the object modification |

Returns an empty DataFrame with this exact schema when `file_path` is absent from all branches.

When `include_superseded=False` (default), fires a SPARQL query against Fuseki to identify datasets tagged with `energy:supersededBy` and drops those rows. The dataset identifier is extracted from the standard path pattern `raw/dataset_{id}/…`; paths that do not match this pattern bypass the filter. If Fuseki is unreachable, the filter step is skipped and all rows are returned. Pass `include_superseded=True` to bypass the filter entirely.

Raises `CesDHQueryError` if the gateway branch list cannot be retrieved. Per-branch LakeFS stat failures (network errors, permissions) are silently skipped.

**`cesdh` wrapper:** `cesdh.get_file_branches_history(file_path, repository, include_superseded=False)` - `repository` is required (second positional argument); raises `ValueError` on empty/blank `file_path`.

#### `get_branch_changes`

```python
def get_branch_changes(
    self,
    branch: str,
    base: str = "main",
) -> pd.DataFrame
```

Returns all active (non-superseded) datasets uploaded to `branch` as a DataFrame. Queries the Fuseki semantic catalog (`energy:lakefsBranch` predicate), which is the authoritative source for branch membership on this platform. The `base` parameter is accepted for API compatibility but is not used in the current catalog-backed implementation.

**Columns:**

| Column | Type | Description |
|---|---|---|
| `path` | str | LakeFS object path relative to repository root (e.g. `raw/dataset_abc/file.csv`) |
| `type` | str | Always `added` and represents an active, non-superseded upload on the branch |
| `size_bytes` | int or None | Physical file size in bytes |
| `last_modified` | str or None | ISO-8601 ingestion timestamp from the catalog |

Returns an empty DataFrame with this exact schema when no active datasets are found on `branch`.

Raises `CesDHQueryError` on catalog query failure.

**`cesdh` wrapper:** `cesdh.get_branch_changes(branch, repository, base="main")` - `repository` is required (second positional argument); raises `ValueError` on empty/blank `branch` or `base`.

#### `relate_data_to_scenarios`

```python
def relate_data_to_scenarios(
    self,
    dataset_id: str,
    scenario_ids: str | list[str],
) -> bool
```

Appends `energy:belongsToScenario` triples to an existing dataset catalog node by calling `POST /datasets/{dataset_id}/scenarios`. Does not overwrite existing scenario links and triples are additive. Safe to call multiple times (SPARQL INSERT DATA is idempotent).

Use this for retrospective binding (linking a dataset to a new scenario after initial upload) or to create many-to-many relationships between a physical file and multiple scenario contexts without re-uploading the file.

Returns `True` when the gateway confirms the update was applied. Raises `requests.HTTPError` on gateway or Fuseki failure.

**`cesdh` wrapper:** `cesdh.relate_data_to_scenarios(dataset_id, scenario_ids, repository)` - `repository` is required (third positional argument); raises `ValueError` on empty/blank `dataset_id`.

#### `unlink_data_from_scenario`

```python
def unlink_data_from_scenario(
    self,
    dataset_id: str,
    scenario_id: str,
) -> bool
```

Surgically removes a single `energy:belongsToScenario` triple from the catalog graph by calling `DELETE /datasets/{dataset_id}/scenarios/{scenario_id}`. Does not delete or alter the physical data payload, the scenario named graph, or any other catalog predicates. Use this to correct a mistaken scenario binding without re-uploading the file.

Safe to call even when the triple no longer exists (no-op). Returns `True` when the gateway confirms the DELETE was executed. Raises `requests.HTTPError` on gateway or Fuseki failure.

**`cesdh` wrapper:** `cesdh.unlink_data_from_scenario(dataset_id, scenario_id, repository)` - `repository` is required (third positional argument); raises `ValueError` on empty/blank `dataset_id` or `scenario_id`.

---

## DataFrame helpers

These four return Pandas DataFrames directly and internalise the SPARQL entirely - you never write
a query or unpack a binding. All four raise [`CesDHQueryError`](#exceptions) on gateway or SPARQL
failure.

#### `scenario_summary`

```python
def scenario_summary(self) -> pd.DataFrame
```

Every active scenario in the repository, one row each.

| Column | Description |
|---|---|
| `scenario_id` | Bare scenario ID (the `scenario_` IRI prefix is stripped) |
| `target_year` | Modelling horizon |
| `geographic_region` | Region string from the scenario metadata |
| `temporal_resolution` | e.g. `hourly` |
| `owner` | Uploader |
| `description` | Free text |
| `version` | Version label |
| `dataset_count` | How many datasets are bound to this scenario |

Returns an empty DataFrame with this exact schema when the repository has no scenarios.

**`cesdh` wrapper:** `cesdh.scenario_summary(repository)`.

#### `get_system_nodes`

```python
def get_system_nodes(self, dataset_id: str) -> pd.DataFrame
```

Every entity instance in the dataset's **inflated** Fuseki system graph. Columns: `entity_id`,
`entity_class`, `name`.

> **Use this, not `list_entities()`, for sub-scenarios.** `list_entities()` loads the *original
> uploaded file* into an in-memory CESDM model; for a sub-scenario that file is a delta, so the
> entity iterator finds almost nothing. `get_system_nodes()` queries the system graph, which holds
> the model already inflated against its parent baseline, and always returns the complete set.

Raises `ValueError` on a blank `dataset_id`.

**`cesdh` wrapper:** `cesdh.get_system_nodes(dataset_id, repository)`.

#### `get_entity_attributes`

```python
def get_entity_attributes(
    self,
    dataset_id: str,
    entity_class: str | None = None,
) -> pd.DataFrame
```

All attribute values from the dataset's system graph in **long format** - one row per
entity × attribute. Columns: `entity_id`, `entity_class`, `attribute`, `value`.

Pass `entity_class` (e.g. `"Demand.DispatchView"`) to restrict to one class; omit it for all
classes. Long format makes it straightforward to pivot, filter, or diff two datasets by merging on
`entity_id`.

Raises `ValueError` on a blank `dataset_id`.

**`cesdh` wrapper:** `cesdh.get_entity_attributes(dataset_id, repository, entity_class=None)`.

#### `get_scenario_lineage`

```python
def get_scenario_lineage(self, scenario_id: str) -> pd.DataFrame
```

The datasets belonging to a scenario **and** to every sub-scenario derived from it.

| Column | Description |
|---|---|
| `dataset_id` | Dataset identifier |
| `title` | `dcat:title` (a composed summary, not the bare filename) |
| `branch` | LakeFS branch |
| `scenario_id` | Which scenario this dataset belongs to |
| `parent_scenario_id` | `None` for root-scenario datasets; the parent for sub-scenario datasets |
| `parent_dataset_ids` | `None` unless `derived_from=` was passed at upload; multiple inputs joined with `\|` in one string |
| `activity_id` | The `prov:Activity` IRI suffix, when lineage was declared |

Raises `ValueError` on a blank `scenario_id`.

**`cesdh` wrapper:** `cesdh.get_scenario_lineage(scenario_id, repository)`.

---

## Project, branch and tag lifecycle

Uploads autoprovision a repository on first use, so these are the *explicit* operations - used
when you want a typo to fail loudly rather than silently create a second project.

#### `create_repository` / `delete_repository`

```python
def create_repository(self) -> dict
def delete_repository(self, confirm: str) -> dict
```

`create_repository()` calls `POST /versioning/repository` and raises `HTTPError 409` if the project
already exists. It is a deliberate pre-flight check: a mistyped project name fails instead of
autoprovisioning a stray repository on the next upload.

`delete_repository(confirm)` calls `DELETE /versioning/repository` and tears the project down
across **all three stores** - Fuseki catalog rows, the LakeFS repository, and the MinIO bucket.
`confirm` must equal the repository name exactly; a mismatch returns `400` and changes nothing.
The response is a per-store report so a partial teardown is visible rather than silent:

```python
cesdh.delete_repository("my-project", confirm="my-project")
# {'datasets_removed': 12, 'graphs_dropped': 12, 'objects_removed': 84,
#  'lakefs_deleted': True, 'bucket_deleted': True, 'warnings': []}
```

This is irreversible. Use it rather than deleting the LakeFS repository by hand - see
[Manage datasets](../how-to/manage-datasets.md#delete-a-whole-project) for why.

**`cesdh` wrappers:** `cesdh.create_repository(repository)`,
`cesdh.delete_repository(repository, confirm)`.

#### `create_branch`

```python
def create_branch(self, branch: str, source: str = "main") -> dict
```

Calls `POST /versioning/branches`. Raises `HTTPError 409` if the branch already exists. Uploads
also create branches implicitly; use this when you want the branch to exist before any data does.

Branch names are validated client-side before any HTTP call: letters, digits, `_` and `-` only, no
leading dash. `experiment/foo` is rejected - use `experiment-foo`.

**`cesdh` wrapper:** `cesdh.create_branch(branch, repository, source="main")`.

#### `create_tag` / `list_tags`

```python
def create_tag(self, tag: str, ref: str = "main") -> dict
def list_tags(self) -> list
```

`create_tag()` calls `POST /versioning/tags` and pins an immutable reference at `ref` (a branch
name or a commit id). Re-creating an existing tag raises `HTTPError 409` rather than repointing it,
so a published reference cannot change meaning underneath whoever cited it.

`list_tags()` calls `GET /versioning/tags` and returns `[{"tag": ..., "commit_id": ...}, ...]`.

A tag is what you hand someone when they will build on your data: a branch name is mutable, a tag
is not.

**`cesdh` wrappers:** `cesdh.create_tag(tag, repository, ref="main")`, `cesdh.list_tags(repository)`.


---

## Exceptions

#### `CesDHQueryError`

```python
from cesdh import CesDHQueryError
```

Raised by the DataFrame helpers (`scenario_summary`, `get_system_nodes`, `get_entity_attributes`,
`get_scenario_lineage`, `get_branch_changes`, `get_file_branches_history`) when the gateway call or
the SPARQL parse fails. Subclasses `RuntimeError`.

```python
try:
    nodes = cesdh.get_system_nodes(did, "project-alpha")
except CesDHQueryError as exc:
    print(f"Query failed: {exc}")
```

Everything else surfaces the underlying `requests.HTTPError` (so `exc.response.status_code` and
`exc.response.json()["detail"]` are available), or a plain `ValueError` / `TypeError` for argument
validation that happens client-side before any HTTP call.

See [Error reference](errors.md) for status codes and gateway error messages.

---

## Next steps

- [Gateway HTTP API](api.md) - the endpoints these methods call.
- [RDF Vocabulary](rdf-vocabulary.md) - predicate names for hand-written SPARQL.
- [Query into DataFrames](../how-to/query-into-dataframes.md) - worked recipes using these methods.
