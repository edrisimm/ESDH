# Gateway HTTP API

Precise specifications for every FastAPI endpoint. All signatures, types and defaults are taken
from the source under `src/gateway/routers/`.

**Base URL (local):** `http://localhost:8080`
**Interactive explorer:** <http://localhost:8080/docs>

For the Python client, see the [SDK reference](sdk.md). For predicate names and graph URIs, see
[RDF Vocabulary](rdf-vocabulary.md).

> **`X-CESDH-Repository` is mandatory** on every endpoint that touches a dataset, the catalog or
> search. There is no server-side default repository. The only two exceptions -
> `GET /repositories` and `GET /catalog/datasets/all` - exist specifically to work *across*
> projects. See [Repositories and branches](../concepts/repositories-and-branches.md).


## FastAPI Endpoints

### `GET /health`

Returns the gateway status and number of CESDM schema classes loaded.

**Response** `200 application/json`
```json
{
  "status": "ok",
  "cesdm_classes_loaded": 105
}
```

---

### `POST /ingress/upload`

Ingest a new energy model file. Validates against the CESDM schema, uploads to LakeFS, and writes DCAT+PROV-O metadata to Fuseki.

**Content-Type:** `multipart/form-data`
**Status on success:** `201`

**Request header (required):**

| Header | Description |
|---|---|
| `X-CESDH-Repository` | Target LakeFS repository (project) to write into. **Mandatory** - there is no server-side default repository. Must pass `valid_repository`'s bucket-safe-name check (`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`, i.e. lowercase alphanumeric and hyphens, 1-63 chars). Missing or invalid header returns `422`. The gateway autoprovisions the LakeFS repository and its dedicated MinIO bucket (`{repository}-bucket`) on first use of a new project name. |

**Form fields:**

| Field | Type | Default | Required | Description |
|---|---|---|---|---|
| `owner` | string | - | yes | Researcher or team identifier (becomes `energy:agent_{owner}` in Fuseki) |
| `version` | string | `"1.0"` | no | Semantic version string (descriptive metadata only - not part of the uniqueness key) |
| `branch` | string | `"main"` | no | LakeFS branch; created automatically if absent |
| `description` | string | `""` | no | Free-text description |
| `scenario_metadata` | string (JSON) | `null` | no | JSON-encoded `ScenarioMetadata` dict (see [Scenario Metadata Schema](#scenario-metadata-schema)). For Tier 3 YAML blueprints this is auto-extracted from the file's `scenario_metadata` section. Explicit supply is optional and only needed to override the embedded values. |
| `force` | bool | `false` | no | Supersede an existing dataset at `(repository, branch, filename)` instead of returning 409 |
| `allow_direct_main` | bool | `false` | no | When `true`, bypass the ephemeral feature-branch workflow and write directly to `main`. Reserved for pre-approved infrastructure or migration operations; leave `false` for all normal uploads |
| `derived_from` | string (JSON) | `null` | no | JSON array of source `dataset_id` strings this dataset was derived from (e.g. `'["dataset_abc123","dataset_def456"]'`) |
| `run_id` | string | `null` | no | Optional identifier grouping multiple output datasets under one `prov:Activity` node; if omitted the activity IRI is auto-named `run_{dataset_id}` |
| `force_tier` | string | `null` | no | Override automatic tier detection: `"generic"` → Tier 1 (bypass validation), `"cesdm"` → Tier 2 (full CESDM validation), `"scenario"` → Tier 3 (full validation + delta inflation) |
| `scenario_ids` | string | `null` | no | Explicit scenario binding: a single scenario ID string, or a JSON-encoded list of strings (e.g. `'["sc_A","sc_B"]'`). Each entry writes one `energy:belongsToScenario` triple to the catalog. When supplied, branch-inference companion binding is bypassed and upload order becomes irrelevant. Omit it to use branch inference (the default): a Tier 3 blueprint on a branch claims that branch, and Tier 1/2 files uploaded to the same branch afterwards are bound to it automatically. Supports many-to-many: a single file can be pinned to multiple scenarios in one call. |
| `commit_message` | string | `null` | no | Replaces the auto-generated LakeFS commit subject line (`ingest: dataset=… owner=… format=…`). The structured commit metadata (`dataset_id`, `owner`, `format`, `ingested_at`) is attached either way, so a custom message adds context without losing machine-readable provenance. |
| `dcat_metadata` | string (JSON) | `null` | no | Standards-aligned discovery metadata written as typed catalog triples. Accepts curated aliases (`carrier`, `unit`, `temporal_resolution`, `license`, `spatial_coverage`, …), CURIEs (`"dcterms:conformsTo"`), and full IRIs (`"<http://example.org/o#archetype>"`). See [RDF Vocabulary - DCAT discovery metadata](rdf-vocabulary.md#dcat-discovery-metadata) for the full alias table, value forms, and the key-validation rules. Unknown keys are **rejected with `422`**, never silently dropped - and the LakeFS write is rolled back first, so a rejected upload leaves no orphaned object. |
| `file` | UploadFile | - | yes | The model file to ingest |

**Uniqueness constraint:** `(repository, branch, filename)` is the logical identity of a dataset - repository is part of the key, not a filter layered on top of it. Uploading the same filename to the same branch of the same repository that already has an active (non-superseded) entry returns `409 Conflict` unless `force=true`. The identical `(branch, filename)` pair in a *different* repository never conflicts: it lives in a distinct MinIO bucket and carries a distinct `energy:inRepository` value. Superseded datasets retain their full Fuseki catalog entry and remain downloadable via `GET /datasets/{dataset_id}/download` - only Fuseki gains two triples (`energy:supersededBy`, `energy:supersededAt`) to mark them inactive.

**Supported file formats:**

| Extension | Validation | Fuseki system graph |
|---|---|---|
| `.yaml`, `.yml` | `model.import_yaml()` + `model.validate()` | **Full shredding** - entity attributes, units, relations at `scenario_content` marker |
| `.json` | `model.import_json()` + `model.validate()` | **Full shredding** - same pipeline as YAML; handles bare and enveloped mappings |
| `.h5`, `.hdf5` | Structural `h5py` check (group names vs. CESDM classes) | **Stub** - `rdf:type` + `fdb:belongsTo` only; timeseries values not shredded |
| `.zip` | Unzipped → `model.import_csv_by_class_wide()` | **Stub** - `rdf:type` + `fdb:belongsTo` only |
| `.csv` | `model.import_csv_by_class_wide()` | **Stub** - `rdf:type` + `fdb:belongsTo` only |

**Response body** (`UploadResponse`):

```json
{
  "status": "success",
  "dataset_id": "dataset_a1b2c3d4e5f6",
  "lakefs_uri": "lakefs://project-alpha/main/raw/dataset_a1b2c3d4e5f6/model.yaml",
  "lakefs_commit_id": "abc123def456...",
  "format_detected": "yaml",
  "validation_status": "passed",
  "validation_hard_errors": [],
  "validation_warnings": [],
  "entity_counts": {"ElectricalBus": 3, "EnergyCarrier": 26},
  "entity_total": 86,
  "file_size_bytes": 7361,
  "checksum": "ef65675e0844...",
  "superseded_dataset_ids": [],
  "lineage_activity_id": null
}
```

| Field | Type | Values |
|---|---|---|
| `status` | string | `"success"` \| `"validation_failed"` |
| `dataset_id` | string | `"dataset_{12 hex chars}"` |
| `lakefs_uri` | string | `"lakefs://{repository}/{branch}/raw/{dataset_id}/{filename}"` - `{repository}` is the value of the caller's `X-CESDH-Repository` header |
| `lakefs_commit_id` | string | LakeFS commit SHA |
| `format_detected` | string | `"json"` \| `"yaml"` \| `"hdf5"` \| `"csv"` \| `"datapackage"` \| `"unknown"` |
| `validation_status` | string | `"passed"` \| `"warnings"` \| `"failed"` |
| `validation_hard_errors` | string[] | Non-empty only when `status == "validation_failed"` |
| `validation_warnings` | string[] | Non-fatal issues; file is still stored |
| `entity_counts` | object | CESDM class name → entity count |
| `entity_total` | integer | Sum of all entity counts |
| `file_size_bytes` | integer | |
| `checksum` | string | SHA-256 hex digest |
| `superseded_dataset_ids` | string[] | IDs of datasets marked superseded when `force=true`; empty otherwise |
| `lineage_activity_id` | string \| null | IRI suffix of the `prov:Activity` node written (e.g. `run_my_sim_001`); `null` if no lineage was declared or if the lineage write failed |

**Error responses:**

| Status | Condition |
|---|---|
| `409` | An active dataset with the same `(repository, branch, filename)` already exists; use `force=true` to supersede |
| `422` | `X-CESDH-Repository` header missing or fails the bucket-safe-name check |
| `422` | CESDM hard validation errors (type errors, missing required attributes) |
| `500` | Fuseki catalog write failed **and** LakeFS rollback succeeded - transaction aborted, no data stored |
| `500` | Fuseki catalog write failed **and** LakeFS rollback also failed - orphaned storage state; contact the platform administrator |
| `502` | LakeFS upload failed |

**CESDM validation error format:**
`"[ClassName:entity_id] <message>"`
Hard errors: message contains `"required"` + `"missing"`, or `"type"` + `"expected"`/`"invalid"`.
All other errors are warnings.

---

### Entity Endpoints

All entity endpoints are prefixed with `/models/{dataset_id}`. The `dataset_id` must correspond to a dataset ingested in the current gateway session (in-memory registry; lost on restart).

#### `POST /models/{dataset_id}/entities` → `201`

Create an entity and optionally set its attributes and relations.

**Request body** (`CreateEntityRequest`):
```json
{
  "class_name": "ElectricalBus",
  "entity_id": "node_CH_ZH",
  "attributes": {
    "name": {"value": "Zürich", "unit": null, "provenance_ref": null},
    "nominal_voltage": {"value": 380.0, "unit": "kV", "provenance_ref": null}
  },
  "relations": {
    "belongsToCarrierDomain": "domain_CH_electricity"
  }
}
```

**Response** (`EntityResponse`):
```json
{
  "entity_id": "node_CH_ZH",
  "class_name": "ElectricalBus",
  "attributes": [{"id": "name", "value": "Zürich", "unit": null, "provenance_ref": null}],
  "relations": [{"id": "belongsToCarrierDomain", "target_entity_ids": ["domain_CH_electricity"]}]
}
```

#### `GET /models/{dataset_id}/entities` → `200`

List entities, optionally filtered by class.

**Query parameter:** `class_name` (string, optional)
**Response:** `List[EntityResponse]`

#### `GET /models/{dataset_id}/entities/{entity_id}` → `200` / `404`

**Response:** `EntityResponse`

#### `PATCH /models/{dataset_id}/entities/{entity_id}` → `200`

Update attributes and/or relations. Existing values are overwritten (PATCH semantics).

**Request body** (`PatchEntityRequest`):
```json
{
  "attributes": {
    "installed_capacity": {"value": 750.0, "unit": "MW"}
  },
  "relations": {}
}
```

#### `DELETE /models/{dataset_id}/entities/{entity_id}` → `204`

Removes the entity from the in-memory model. Does not clean up dangling relation references pointing to the deleted entity.

---

### Schema Endpoints

All prefixed with `/models/{dataset_id}/schema`.

| Method | Path | Response | Content-Type |
|---|---|---|---|
| `GET` | `/classes` | `["ClassName", ...]` sorted alphabetically | `application/json` |
| `GET` | `/classes/{class_name}` | Class definition object (attributes, relations, parents, abstract flag) | `application/json` |
| `GET` | `/tree` | ASCII inheritance tree | `text/plain` |
| `GET` | `/json-schema` | JSON Schema (draft 2020-12) describing the full model export structure | `application/json` |

---

### Export Endpoints

All prefixed with `/models/{dataset_id}/export`. All return `Content-Disposition: attachment`.

| Method | Path | Content-Type | Notes |
|---|---|---|---|
| `GET` | `/json` | `application/json` | CESDM JSON export (hierarchical by class) |
| `GET` | `/yaml` | `application/yaml` | Same structure as JSON export |
| `GET` | `/csv` | `application/zip` | ZIP of per-class wide-format CSVs |
| `GET` | `/datapackage` | `application/zip` | ZIP of Frictionless Data Package (CSVs + schema.json files) |
| `GET` | `/json-schema` | `application/json` | JSON Schema for the model's entity structure |

#### `POST /models/{dataset_id}/import` → `200`

Merge additional entities from a second file into an existing dataset's model.

**Request:** `multipart/form-data` with `file` field.
**Response:**
```json
{
  "entity_counts": {"EnergyCarrier": 5},
  "validation_hard_errors": [],
  "validation_warnings": []
}
```

---

### Search and Resolve Endpoints

#### `GET /search`

Translates a natural language query to SPARQL and executes it against Fuseki.

**Request header (required):** `X-CESDH-Repository` (see [`valid_repository`](#post-ingressupload) above). Results are scoped to this repository only - there is no cross-repository query mode via this endpoint.

**Query parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `q` | string | – | The natural-language question (required) |
| `limit` | int | `100` | Maximum results, `1`–`1000`. Injected as a `LIMIT` clause into the generated SPARQL. Note the SDK's `search()` defaults to `10`, not `100`. |

**Response** (`SearchResponse`):
```json
{
  "query": "find all datasets uploaded by alice",
  "sparql_executed": "SELECT ?dataset ?title ... LIMIT 100",
  "translation_method": "llm",
  "results": [{"dataset": "...", "title": "..."}],
  "result_count": 1
}
```

`translation_method` reports which path produced the SPARQL:

- `"llm"` - the configured model returned a query that passed the safety blocklist.
- `"template"` - one of four hardcoded keyword patterns (by owner, by region, by year, by entity
  class) was used instead. This happens when `OPENAI_API_KEY` is unset, when the LLM call raises
  (Ollama unreachable, timeout), **or** when the generated SPARQL trips the blocklist.

Either way the query executes; `"template"` is a degraded result, not an error.

#### `POST /search/sparql`

Execute a SPARQL query directly. Read-only SELECT/ASK/CONSTRUCT/DESCRIBE only.

**Request header (required):** `X-CESDH-Repository`. Repository scoping is applied to every query on this endpoint (see the limitation in
[Semantic search](../concepts/capabilities/semantic-search.md#known-limitation-catalog-metadata-is-not-fully-isolated)
- a query that does not bind `?dataset` is not row-restricted): `inject_repo_filter()` locates every `GRAPH <...>` / `GRAPH ?var` block in the query (correct nested-brace matching, not just the first occurrence) and restricts each one - the shared catalog graph via a row-level `energy:inRepository` match, every other graph (per-dataset system graphs, per-scenario graphs) via a self-referential `energy:inRepository` stamp carried on the graph's own IRI since ingestion time. A query with no `GRAPH` clause at all (and therefore no graph to scope) is rejected with `400`, not silently executed unscoped.

**Request body:**
```json
{"query": "SELECT ?dataset WHERE { GRAPH <http://energy.ethz.ch/graph/catalog> { ?dataset a dcat:Dataset } }"}
```

**Blocked keywords** (returns `400`): `INSERT`, `DELETE`, `DROP`, `CLEAR`, `LOAD`, `CREATE`, `COPY`, `MOVE`, `ADD`, `SERVICE`

**Unscopable query** (returns `400`): a query with no `GRAPH <...>` clause cannot be restricted to one repository and is rejected before it reaches Fuseki.

**Response:** `SearchResponse`

#### `GET /datasets/{dataset_id}/resolve`

Resolve a `dataset_id` to its storage and format metadata via Fuseki.

**Request header (required):** `X-CESDH-Repository`. The gateway checks that the dataset's stored `energy:inRepository` matches the header; a mismatch (or a caller in the wrong project) returns `404`, not another tenant's data.

**Response** (`DatasetResolveResponse`):
```json
{
  "dataset_id": "dataset_abc123",
  "lakefs_uri": "lakefs://project-alpha/main/raw/dataset_abc123/model.yaml",
  "format": "yaml",
  "branch": "main",
  "validation_status": "passed",
  "entity_counts": {}
}
```

---

### `GET /datasets/{dataset_id}/download`

Download the raw file for a dataset. The gateway resolves the `lakefs_uri` from Fuseki, fetches the file from LakeFS using its own credentials, and streams it back. No LakeFS credentials are required from the caller.

**Request header (required):** `X-CESDH-Repository`. Enforces the same tenant-isolation check as `resolve` - a caller cannot download a dataset belonging to a different repository even with a valid `dataset_id`.

**Response:** `application/octet-stream` with `Content-Disposition: attachment; filename="{original filename}"`

**Error responses:**

| Status | Condition |
|---|---|
| `404` | `dataset_id` not found in Fuseki, file no longer present in LakeFS, or dataset belongs to a different repository than the one in `X-CESDH-Repository` |
| `422` | `X-CESDH-Repository` header missing or invalid |
| `502` | LakeFS returned an unexpected error |
| `503` | Fuseki unavailable |

---

### `POST /datasets/{dataset_id}/scenarios`

Append `energy:belongsToScenario` triples to an existing dataset catalog node without re-uploading the file. Safe to call multiple times. SPARQL INSERT DATA is idempotent. Use this for retrospective binding (linking a dataset to a scenario after initial upload) or to create many-to-many relationships.

**Content-Type:** `application/json`
**Status on success:** `200`

**Request header (required):** `X-CESDH-Repository`. Enforces the same tenant-isolation check as `resolve`/`download` - a mismatch between the header and the dataset's stored `energy:inRepository` returns `404`.

**Request body:**

```json
{"scenario_ids": ["sc_baseline_2030", "sc_variant_2030"]}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `scenario_ids` | string[] | yes | One or more scenario ID strings. Each produces one `energy:belongsToScenario energy:scenario_{id}` triple in the catalog graph. |

**Response body:**

```json
{
  "dataset_id": "dataset_abc123",
  "linked": true,
  "scenario_count": 2
}
```

**Error responses:**

| Status | Condition |
|---|---|
| `422` | `scenario_ids` is empty or contains only blank entries |
| `503` | Fuseki unavailable |

---

### `DELETE /datasets/{dataset_id}/scenarios/{scenario_id}`

Removes exactly one `energy:belongsToScenario` triple from the Fuseki catalog graph. Does not delete the physical file in LakeFS, modify the scenario named graph, or affect any other catalog predicates. Safe to call even when the triple no longer exists, SPARQL `DELETE DATA` on an absent triple is a no-op in SPARQL 1.1.

**Status on success:** `200`

**Request header (required):** `X-CESDH-Repository`. Enforces the same tenant-isolation check as the other dataset endpoints.

**Path parameters:**

| Parameter | Type | Description |
|---|---|---|
| `dataset_id` | string | Dataset identifier (returned by `POST /ingress/upload`) |
| `scenario_id` | string | Scenario ID string to unlink (not the full URI but the bare ID, e.g. `baseline_SC_NT_SY_2030_WY_2009`) |

**Response body:**

```json
{"dataset_id": "dataset_abc123", "scenario_id": "baseline_SC_NT_SY_2030_WY_2009", "unlinked": true}
```

**Error responses:**

| Status | Condition |
|---|---|
| `422` | `dataset_id` or `scenario_id` is empty or blank |
| `503` | Fuseki unavailable |

---

### `DELETE /datasets/{dataset_id}`

Atomically removes the dataset file from LakeFS (staged delete + commit) and all its triples from the Fuseki catalog graph.

**Status on success:** `200`

**Request header (required):** `X-CESDH-Repository`. The gateway checks that the dataset's stored `energy:inRepository` matches the header before deleting; a mismatch returns `404` rather than deleting another tenant's data.

**Response** (`DatasetDeleteResponse`):
```json
{
  "dataset_id": "dataset_abc123",
  "lakefs_commit_id": "a1b2c3def456..."
}
```

**Error responses:**

| Status | Condition |
|---|---|
| `404` | `dataset_id` not found in Fuseki, or dataset belongs to a different repository than `X-CESDH-Repository` |
| `422` | `X-CESDH-Repository` header missing or invalid |
| `502` | LakeFS file deletion or commit failed (Fuseki metadata not yet touched) |
| `503` | Fuseki unavailable, or Fuseki update failed after LakeFS deletion (partial state - see detail message) |

---

### `DELETE /scenarios/{scenario_id}`

Removes a scenario's named graph from Fuseki and unlinks all associated datasets from the scenario (removes their `energy:belongsToScenario` triple). The datasets themselves are not deleted unless `cascade=true`.

**Request header (required):** `X-CESDH-Repository`. Results and cascading deletes are scoped to this repository.

**Query parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `force` | bool | `false` | Proceed even if other scenarios reference this one as `baselineScenario` or `referenceScenario` |
| `cascade` | bool | `false` | Also delete all associated dataset files from LakeFS and their catalog triples from Fuseki |

**Status on success:** `200`

**Response** (`ScenarioDeleteResponse`):
```json
{
  "scenario_id": "SC_CH_2040_highRE",
  "datasets_unlinked": 3,
  "datasets_deleted": 0
}
```

`datasets_deleted` is non-zero only when `cascade=true`.

**Error responses:**

| Status | Condition |
|---|---|
| `409` | Other scenarios reference this one; use `?force=true` to override |
| `503` | Fuseki unavailable |

---

## Catalog Endpoints

Deterministic, structured metadata endpoints implemented in `src/gateway/routers/catalog.py` and
`src/gateway/routers/repositories.py`. Unlike `GET /search`, none of these call the NL/LLM
translation layer - they run pre-written SPARQL directly.

#### `GET /repositories`

Lists every provisioned LakeFS repository (project) on the platform, fully paginated internally.
**Not scoped by `X-CESDH-Repository`** - this endpoint's purpose is discovery *across* projects,
used to populate a repository picker before the caller scopes subsequent calls to one of them.

**Response:** `200 application/json`
```json
["project-alpha", "project-beta"]
```

**Error responses:** `503` if LakeFS is unavailable.

---

#### `GET /catalog/branches`

**Request header (required):** `X-CESDH-Repository`.

Lists every branch with a dataset count and the most recent upload timestamp, scoped to the
caller's repository. Excludes superseded datasets from the count.

**Response:** `200 application/json`
```json
[{"branch": "main", "dataset_count": 12, "last_uploaded": "2026-06-12T10:00:00Z"}]
```

---

#### `GET /catalog/scenarios`

**Request header (required):** `X-CESDH-Repository`.

Lists every scenario referenced by `energy:belongsToScenario` in the repository's catalog graph,
with name, target year, region, temporal resolution, and dataset count.

**Response:** `200 application/json`
```json
[{"scenario_id": "SC_CH_2040", "name": "Switzerland 2040", "target_year": 2040, "region": "Switzerland", "temporal_resolution": "hourly", "dataset_count": 4}]
```

---

#### `GET /catalog/datasets`

**Request header (required):** `X-CESDH-Repository`.

Faceted dataset listing scoped to one repository. All query parameters are optional and
combinable.

**Query parameters:**

| Parameter | Type | Default | Description |
|---|---|---|---|
| `branch` | string | - | Filter by branch name (rejected with `422` if it contains spaces) |
| `format` | string | - | Filter by file format (`yaml`, `csv`, `hdf5`, `json`, `datapackage`) |
| `entity_class` | string | - | Filter to datasets containing this CESDM entity class |
| `scenario` | string | - | Filter by scenario ID (partial match) |
| `limit` | int | `100` | Maximum results, `1`-`1000` |

**Response:** `200 application/json` - `List[DatasetSummary]` (`src/gateway/models/catalog.py`):

| Field | Type | Notes |
|---|---|---|
| `dataset_id` | str | |
| `title` | str | `dcat:title` - a composed summary (`file.yaml · ElectricalBus(3) (CH; 2040)`), **not** the bare filename |
| `format` | str | `yaml` \| `json` \| `csv` \| `hdf5` \| `datapackage` |
| `branch` | str | |
| `owner` | str | |
| `uploaded` | str | ISO-8601 |
| `validation_status` | str | |
| `entity_classes` | str[] | CESDM classes present |
| `keywords` | str[] | `dcat:keyword` tags derived at ingest from entity classes, scenario region / target year, and format. Defaults to `[]` for rows catalogued before keyword enrichment landed. |
| `carrier` | str \| null | Only when the uploader supplied `dcat_metadata` |
| `unit` | str \| null | " |
| `temporal_resolution` | str \| null | " |
| `license` | str \| null | " |
| `file_size_kb` | int \| null | |
| `repository` | str \| null | Which project the row came from; always populated by `/catalog/datasets/all` |

---

#### `GET /catalog/datasets/all`

The same faceted lookup as `GET /catalog/datasets`, run once per provisioned repository and
merged. **Not scoped by `X-CESDH-Repository`** - that header is irrelevant here and is ignored if
sent. Accepts the identical `branch` / `format` / `entity_class` / `scenario` / `limit` query
parameters, applied independently within each repository before the merge; `limit` also caps the
final merged, time-sorted result set.

Internally calls `list_repositories()` to discover every project, then runs the exact same
repository-scoped SPARQL (`inject_repo_filter()`) once per repository - this never executes a
single unscoped, cross-tenant query. Each row carries its source `repository`, letting callers
tell projects apart in a combined view.

**Error responses:** `503` if LakeFS is unavailable (repository discovery failed).

---

#### `GET /catalog/entity-classes`

**Request header (required):** `X-CESDH-Repository`.

Lists every CESDM entity class present in the repository's catalog with a dataset count,
ordered by count descending.

**Response:** `200 application/json`
```json
[{"class_name": "ElectricalBus", "dataset_count": 8}]
```

---

---

## Repository, Branch and Tag Endpoints

Implemented in `src/gateway/routers/versioning.py`, mounted under `/versioning`. Every route here
requires `X-CESDH-Repository` and is scoped to that one project. (The unscoped cross-project
listing is `GET /repositories`, documented under [Catalog Endpoints](#get-repositories).)

Two design rules run through this router:

- **Creation is strict.** Creating a repository or branch that already exists returns `409`, never
  a silent no-op - so a mistyped project name surfaces immediately instead of quietly provisioning
  a second repository. Autoprovisioning on first upload is unaffected and remains the default path.
- **Tags are immutable.** Re-creating an existing tag returns `409` rather than repointing it. A
  published reference must not change meaning underneath whoever cited it.

#### `POST /versioning/repository`

Explicitly create the repository named by `X-CESDH-Repository`. Takes no body.

**Status on success:** `201`

**Response** (`RepositoryCreateResponse`):
```json
{"repository": "project-alpha", "created": true}
```

| Status | Condition |
|---|---|
| `400` | LakeFS rejected the name |
| `409` | The repository already exists |
| `422` | `X-CESDH-Repository` missing or fails the bucket-safe-name check |
| `503` | LakeFS unavailable |

#### `POST /versioning/branches`

**Request body** (`BranchCreateRequest`):
```json
{"branch": "experiment-ch-2040", "source": "main"}
```

| Field | Type | Default | Description |
|---|---|---|---|
| `branch` | string | – | New branch name. Letters, digits, `_` and `-` only; no slashes, no leading dash |
| `source` | string | `"main"` | Branch or commit id to fork from |

**Status on success:** `201`

**Response** (`BranchCreateResponse`):
```json
{"repository": "project-alpha", "branch": "experiment-ch-2040", "source": "main", "head": "a1b2c3…"}
```

| Status | Condition |
|---|---|
| `400` | LakeFS rejected the branch name |
| `409` | The branch already exists |
| `503` | LakeFS unavailable |

#### `POST /versioning/tags`

Pin an immutable, citable reference at a branch head or a commit id.

**Request body** (`TagCreateRequest`):
```json
{"tag": "v1-0-0-raw-data", "ref": "main"}
```

| Field | Type | Default | Description |
|---|---|---|---|
| `tag` | string | – | Tag name; immutable once created |
| `ref` | string | `"main"` | Branch name or commit id the tag points at |

**Status on success:** `201`

**Response** (`TagResponse`):
```json
{"repository": "project-alpha", "tag": "v1-0-0-raw-data", "commit_id": "a1b2c3…"}
```

| Status | Condition |
|---|---|
| `400` | LakeFS rejected the tag name or the ref does not resolve |
| `409` | The tag already exists - tags are never silently repointed |
| `503` | LakeFS unavailable |

#### `GET /versioning/tags`

Every tag in this repository.

**Response:** `200 application/json` - `List[TagResponse]`

| Status | Condition |
|---|---|
| `503` | LakeFS unavailable |

#### `DELETE /versioning/repository`

Tear a project down across **all three stores**: Fuseki catalog rows and per-dataset system graphs,
the LakeFS repository, and the dedicated MinIO bucket. Irreversible.

**Query parameter (required):**

| Parameter | Type | Description |
|---|---|---|
| `confirm` | string | Must equal the repository name exactly. A mismatch returns `400` and changes nothing. |

Teardown order is deliberate - catalog first (so nothing points at storage that is about to
vanish), then LakeFS, then the bucket. Each step is reported independently, so a partial teardown
is visible rather than silent.

**Response** (`RepositoryDeleteResponse`):
```json
{
  "repository": "project-alpha",
  "datasets_removed": 12,
  "graphs_dropped": 12,
  "objects_removed": 84,
  "lakefs_deleted": true,
  "bucket_deleted": true,
  "scenario_graphs_dropped": 3,
  "scenario_graphs_retained": 1,
  "warnings": [
    "scenario 'shared_baseline_2030': graph retained - still owned by 1 other repository/ies; only this project's claim was removed"
  ]
}
```

| Field | Meaning |
|---|---|
| `datasets_removed` | Catalog entries purged |
| `graphs_dropped` | Per-dataset system graphs dropped |
| `objects_removed` | Objects deleted from the MinIO bucket |
| `scenario_graphs_dropped` | Scenario graphs this project **solely** owned, dropped along with their catalog metadata layer |
| `scenario_graphs_retained` | Scenario graphs left in place because another project still owns them - only this project's ownership stamp was removed |

`warnings` carries a message per store that failed **and** one per retained scenario graph; the call
still returns `200` so the successful steps are not hidden behind an error.

> **Why scenario graphs can be shared.** A scenario graph URI is
> `…/graph/scenario/{scenario_id}` with no repository segment, so two projects using the same
> `scenario_id` write into the same graph, which then carries one `energy:inRepository` stamp per
> owner. Teardown drops a scenario graph only when the project being deleted is its sole owner;
> otherwise it removes just that project's stamp and reports the retention. The catalog metadata
> layer for a scenario carries no repository stamp of its own, so it is purged only once sole
> ownership has been established.

| Status | Condition |
|---|---|
| `400` | `confirm` does not match the repository name |
| `422` | `X-CESDH-Repository` missing or invalid |
| `503` | Fuseki unavailable (dataset enumeration failed before any deletion) |

> **Why this endpoint exists.** Deleting a LakeFS repository out of band desynchronises the
> platform in a non-obvious way: Fuseki keeps the catalog rows (and `DELETE /datasets/{id}` can no
> longer remove them, because it tries to delete a LakeFS object that is already gone and fails
> first), and MinIO keeps the bucket, so LakeFS refuses to recreate the project - *"storage
> namespace already in use"* - and the name is burned.


## Scenario Metadata Schema

The `scenario_metadata` form field on `POST /ingress/upload` accepts a JSON-encoded object with these fields (drawn from `ScenarioMetadata` and `SystemMetadata` in `tools/scenario_manager.py`):

```json
{
  "scenario_id": "SC_CH_2040",
  "scenario_name": "Switzerland 2040",
  "author": "researcher_a",
  "reference_scenario_id": "SC_CH_2020",
  "baseline_scenario_id": "SC_CH_2020_actual",
  "version": "1.0",
  "description": "...",
  "main_assumptions": "...",
  "scenario_code": "CH40",
  "system": {
    "system_reference_year": 2020,
    "target_year": 2040,
    "geographic_region": "Switzerland",
    "spatial_resolution": "NUTS2",
    "temporal_resolution": "hourly",
    "weather_year": 2012
  }
}
```

All fields except `scenario_id` are optional.

---


---

## Next steps

- [Python SDK](sdk.md) - the client that wraps these endpoints.
- [RDF vocabulary](rdf-vocabulary.md) - the triples these endpoints write and query.
- [Errors](errors.md) - every status code in one table.
- [How-to guides](../how-to/index.md) - these endpoints applied to tasks.
